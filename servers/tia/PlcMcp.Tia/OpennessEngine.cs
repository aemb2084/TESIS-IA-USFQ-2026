using System;
using System.Collections.Concurrent;
using System.Collections.Generic;
using System.IO;
using System.Security;
using System.Threading;
using System.Threading.Tasks;
using PlcMcp.Common.Session;
using Siemens.Engineering;
using Siemens.Engineering.Compiler;
using Siemens.Engineering.HW;
using Siemens.Engineering.HW.Features;
using Siemens.Engineering.HW.HardwareCatalog;
using Siemens.Engineering.SW;
using Siemens.Engineering.SW.Tags;

namespace PlcMcp.Tia
{
    /// <summary>
    /// One dedicated STA thread that runs every Openness call of a portal connection: the
    /// objects of Openness are used from the thread that created them.
    /// </summary>
    internal sealed class OpennessWorker : IDisposable
    {
        private readonly BlockingCollection<Action> _queue = new BlockingCollection<Action>();
        private readonly Thread _thread;

        public OpennessWorker()
        {
            _thread = new Thread(Loop) { IsBackground = true, Name = "openness-worker" };
            _thread.SetApartmentState(ApartmentState.STA);
            _thread.Start();
        }

        public Task<T> Run<T>(Func<T> action)
        {
            var completion = new TaskCompletionSource<T>(TaskCreationOptions.RunContinuationsAsynchronously);
            _queue.Add(() =>
            {
                try
                {
                    completion.SetResult(action());
                }
                catch (Exception error)
                {
                    completion.SetException(error);
                }
            });
            return completion.Task;
        }

        /// <summary>Runs an action on the worker thread and waits for it.</summary>
        public T Invoke<T>(Func<T> action)
        {
            if (Thread.CurrentThread == _thread)
            {
                return action();
            }
            return Run(action).GetAwaiter().GetResult();
        }

        public void Dispose() => _queue.CompleteAdding();

        private void Loop()
        {
            foreach (var action in _queue.GetConsumingEnumerable())
            {
                action();
            }
        }
    }

    /// <summary>A TIA Portal instance this process started, with the thread that owns it.</summary>
    internal sealed class PortalConnection
    {
        public PortalConnection(TiaPortal portal, OpennessWorker worker, int processId)
        {
            Portal = portal;
            Worker = worker;
            ProcessId = processId;
        }

        public TiaPortal Portal { get; }

        public OpennessWorker Worker { get; }

        public int ProcessId { get; }
    }

    /// <summary>
    /// Opens TIA Portal V20 without user interface for the session supervisor. Each attempt has
    /// its own thread, because a failed connection can block for minutes (TESIS-IA, evidence
    /// 0003); only an attempt that answers in time is adopted by the engine.
    /// </summary>
    internal sealed class OpennessLauncher : ISessionLauncher
    {
        private readonly OpennessEngine _engine;
        private readonly OwnPortalProcesses _own;
        private readonly Action<string> _log;

        public OpennessLauncher(OpennessEngine engine, OwnPortalProcesses own, Action<string> log)
        {
            _engine = engine;
            _own = own;
            _log = log;
        }

        public async Task<IReadOnlyCollection<int>> LaunchAsync(CancellationToken cancellation)
        {
            var worker = new OpennessWorker();
            // An attempt that never answers cannot report its PID. When the supervisor gives it
            // up, the TIA Portal it started is found as a new child of this process and closed.
            var before = _own.Snapshot();
            var abandoned = cancellation.Register(() =>
            {
                foreach (var pid in _own.CloseStartedSince(before))
                {
                    _log($"[{ServerInfo.Platform}] session: closed own TIA Portal PID {pid} of an attempt that did not answer");
                }
            });
            PortalConnection connection;
            try
            {
                connection = await worker.Run(() =>
                {
                    var portal = new TiaPortal(TiaPortalMode.WithoutUserInterface);
                    return new PortalConnection(portal, worker, portal.GetCurrentProcess().Id);
                }).ConfigureAwait(false);
            }
            catch
            {
                worker.Dispose();
                throw;
            }
            if (!cancellation.IsCancellationRequested)
            {
                _own.MarkAdopted(connection.ProcessId);
                _engine.Adopt(connection);
            }
            abandoned.Dispose();
            // Returned also when the attempt was abandoned: the supervisor then closes this PID.
            return new[] { connection.ProcessId };
        }
    }

    /// <summary>The real <see cref="ITiaEngine"/>: TIA Portal V20 through Openness V20.</summary>
    internal sealed partial class OpennessEngine : ITiaEngine, ITiaCompilerEngine, IDisposable
    {
        private const string EthernetSubnet = "System:Subnet.Ethernet";
        private readonly Dictionary<int, DeviceItem> _modules = new Dictionary<int, DeviceItem>();
        private PortalConnection? _connection;
        private Project? _project;
        private Device? _station;
        private DeviceItem? _cpu;
        private PlcTagTable? _tagTable;

        public bool IsConnected => _connection != null;

        /// <summary>Path of the project file that is open, or null.</summary>
        public string? OpenProjectPath { get; private set; }

        public void Adopt(PortalConnection connection) => _connection = connection;

        public string CreateProject(string folder, string name) => Invoke(() =>
        {
            CloseProject();
            _project = Portal.Projects.Create(new DirectoryInfo(folder), name);
            OpenProjectPath = _project.Path.FullName;
            return OpenProjectPath;
        });

        public void CreateStation(string typeIdentifier, string plcName, string stationName) => Invoke(() =>
        {
            _station = Project.Devices.CreateWithItem(typeIdentifier, plcName, stationName);
            _cpu = FindCpu(_station)
                ?? throw new InvalidOperationException("The station has no item with PLC software.");
            return true;
        });

        public string? ResolveType(string catalogRef) => Invoke(() =>
        {
            CatalogEntry? best = null;
            foreach (var entry in Portal.HardwareCatalog.Find(catalogRef))
            {
                if (best == null || string.CompareOrdinal(entry.Version, best.Version) > 0)
                {
                    best = entry;
                }
            }
            return best?.TypeIdentifier;
        });

        public void PlugModule(int slot, string typeIdentifier, string name) => Invoke(() =>
        {
            var rack = Rack();
            if (!rack.CanPlugNew(typeIdentifier, name, slot))
            {
                throw new InvalidOperationException(
                    $"CanPlugNew returned false for {typeIdentifier} in slot {slot} of {rack.Name}.");
            }
            _modules[slot] = rack.PlugNew(typeIdentifier, name, slot);
            return true;
        });

        public int StartAddress(int slot, bool output) => Invoke(() =>
        {
            if (!_modules.TryGetValue(slot, out var module))
            {
                throw new InvalidOperationException($"No module was plugged into slot {slot}.");
            }
            var wanted = output ? AddressIoType.Output : AddressIoType.Input;
            var items = new List<DeviceItem> { module };
            Flatten(module.DeviceItems, items);
            foreach (var item in items)
            {
                foreach (var address in item.Addresses)
                {
                    if (address.IoType == wanted)
                    {
                        return address.StartAddress;
                    }
                }
            }
            throw new InvalidOperationException($"The module of slot {slot} has no {wanted} address range.");
        });

        public void ConnectIp(string subnetName, string ip) => Invoke(() =>
        {
            var subnet = Project.Subnets.Create(EthernetSubnet, subnetName);
            var items = new List<DeviceItem>();
            Flatten(Station.DeviceItems, items);
            foreach (var item in items)
            {
                var network = item.GetService<NetworkInterface>();
                if (network == null || network.Nodes.Count == 0)
                {
                    continue;
                }
                var node = network.Nodes[0];
                node.SetAttribute("Address", ip);
                node.ConnectToSubnet(subnet);
                return true;
            }
            throw new InvalidOperationException("The station has no network interface.");
        });

        public bool Protect(SecureString password) => Invoke(() =>
        {
            var cpu = Cpu;
            var access = cpu.GetService<PlcAccessLevelProvider>();
            access?.SetPassword(PlcProtectionAccessLevel.FullAccess, password);
            var secret = cpu.GetService<PlcMasterSecretConfigurator>();
            secret?.Protect(password);
            return access != null || secret != null;
        });

        /// <summary>
        /// Measured in TIA Portal V20: a new
        /// CPU protects its confidential data and gives no access without a password, and does
        /// not compile until both have one. Removing the first and giving full access leaves 0
        /// errors. A CPU with access control by users (S7-1200 V4.7) has no access levels: its
        /// access control is turned off instead.
        /// </summary>
        public bool Unprotect() => Invoke(() =>
        {
            var cpu = Cpu;
            var secret = cpu.GetService<PlcMasterSecretConfigurator>();
            secret?.Unprotect();
            var control = cpu.GetService<PlcAccessControlConfigurationProvider>();
            if (control != null)
            {
                control.PlcAccessControlConfiguration = PlcAccessControlConfiguration.Disabled;
            }
            var access = cpu.GetService<PlcAccessLevelProvider>();
            if (access != null)
            {
                access.PlcProtectionAccessLevel = PlcProtectionAccessLevel.FullAccess;
            }
            return secret != null || control != null || access != null;
        });

        public void CreateTagTable(string name) => Invoke(() =>
        {
            var software = Cpu.GetService<SoftwareContainer>()?.Software as PlcSoftware
                ?? throw new InvalidOperationException("The CPU has no PLC software.");
            _tagTable = software.TagTableGroup.TagTables.Create(name);
            return true;
        });

        public void CreateTag(string table, string name, string dataType, string address) => Invoke(() =>
        {
            var tags = _tagTable ?? throw new InvalidOperationException($"The tag table {table} was not created.");
            tags.Tags.Create(name, dataType, address);
            return true;
        });

        public void Save() => Invoke(() =>
        {
            Project.Save();
            return true;
        });

        /// <summary>
        /// Saves the open project and closes it. TIA Portal stays open without a project, which
        /// frees the project for the TIA Portal of the engineer; the next call opens it again.
        /// </summary>
        public void SaveAndClose() => Invoke(() =>
        {
            Project.Save();
            CloseProject();
            return true;
        });

        public IReadOnlyList<TiaCompilerMessage> Compile(string projectPath) => Invoke(() =>
        {
            EnsureOpen(projectPath);
            var messages = new List<TiaCompilerMessage>();
            foreach (var result in CompileAll())
            {
                Leaves(result.Messages, messages);
            }
            return (IReadOnlyList<TiaCompilerMessage>)messages;
        });

        public void Dispose()
        {
            var connection = _connection;
            if (connection == null)
            {
                return;
            }
            try
            {
                connection.Worker.Invoke(() =>
                {
                    CloseProject();
                    connection.Portal.Dispose();
                    return true;
                });
            }
            finally
            {
                connection.Worker.Dispose();
                _connection = null;
            }
        }

        internal T Invoke<T>(Func<T> action)
        {
            var connection = _connection ?? throw new InvalidOperationException("There is no session with TIA Portal.");
            return connection.Worker.Invoke(action);
        }

        internal DeviceItem Cpu => _cpu ?? throw new InvalidOperationException("The CPU was not inserted.");

        private TiaPortal Portal => _connection!.Portal;

        private Project Project => _project ?? throw new InvalidOperationException("No project is open.");

        private Device Station => _station ?? throw new InvalidOperationException("The station was not created.");

        private DeviceItem Rack() =>
            Station.DeviceItems.Count > 0
                ? Station.DeviceItems[0]
                : throw new InvalidOperationException("The station has no rack.");

        /// <summary>
        /// Compiles the hardware and then the software of the CPU. The compilable service of the
        /// CPU item only compiles the hardware configuration; the blocks are compiled by the
        /// service of its PLC software (measured in TESIS-TASK-C5-FACTIBILIDAD).
        /// </summary>
        private List<CompilerResult> CompileAll()
        {
            var hardware = Cpu.GetService<ICompilable>()
                ?? throw new InvalidOperationException("The CPU cannot be compiled.");
            var results = new List<CompilerResult> { hardware.Compile() };
            var software = (Cpu.GetService<SoftwareContainer>()?.Software as PlcSoftware)?.GetService<ICompilable>();
            if (software != null)
            {
                results.Add(software.Compile());
            }
            return results;
        }

        /// <summary>Opens the project unless it is the open one, and finds its CPU.</summary>
        private void EnsureOpen(string projectPath)
        {
            if (!string.Equals(OpenProjectPath, projectPath, StringComparison.OrdinalIgnoreCase))
            {
                CloseProject();
                _project = Portal.Projects.Open(new FileInfo(projectPath));
                OpenProjectPath = _project.Path.FullName;
            }
            if (_cpu == null)
            {
                foreach (var device in Project.Devices)
                {
                    _cpu = FindCpu(device);
                    if (_cpu != null)
                    {
                        _station = device;
                        break;
                    }
                }
            }
        }

        private void CloseProject()
        {
            _project?.Close();
            _project = null;
            _station = null;
            _cpu = null;
            _tagTable = null;
            _modules.Clear();
            OpenProjectPath = null;
        }

        /// <summary>The device item that carries the PLC software: the CPU itself.</summary>
        private static DeviceItem? FindCpu(Device station)
        {
            var items = new List<DeviceItem>();
            Flatten(station.DeviceItems, items);
            foreach (var item in items)
            {
                if (item.GetService<SoftwareContainer>()?.Software is PlcSoftware)
                {
                    return item;
                }
            }
            return null;
        }

        /// <summary>
        /// Openness gives the compiler messages as a tree; only the leaves say what is wrong.
        /// </summary>
        private static void Leaves(CompilerResultMessageComposition messages, List<TiaCompilerMessage> into) =>
            Leaves(messages, into, new List<string>());

        private static void Leaves(CompilerResultMessageComposition messages, List<TiaCompilerMessage> into, List<string> parents)
        {
            foreach (CompilerResultMessage message in messages)
            {
                if (message.Messages.Count == 0 && message.State != CompilerResultState.Success)
                {
                    into.Add(new TiaCompilerMessage(
                        message.State.ToString(), message.Path ?? "", message.Description ?? "", parents.ToArray()));
                }
                parents.Add(message.Path ?? "");
                Leaves(message.Messages, into, parents);
                parents.RemoveAt(parents.Count - 1);
            }
        }

        private static void Flatten(DeviceItemComposition items, List<DeviceItem> into)
        {
            foreach (DeviceItem item in items)
            {
                into.Add(item);
                Flatten(item.DeviceItems, into);
            }
        }
    }
}
