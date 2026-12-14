using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Linq;
using System.Management;
using PlcMcp.Common.Session;

namespace PlcMcp.Tia
{
    /// <summary>
    /// The TIA Portal processes this server started, found as its own child processes. A
    /// connection attempt that never answers cannot report the PID of the Portal it launched, so
    /// that process would stay open; being a child of this process proves it is the server's and
    /// not one the engineer opened, so it can be closed when the attempt is
    /// abandoned.
    /// </summary>
    public sealed class OwnPortalProcesses
    {
        public const string PortalProcessName = "Siemens.Automation.Portal.exe";

        private readonly Func<IReadOnlyCollection<int>> _listChildren;
        private readonly Action<int> _terminate;
        private readonly HashSet<int> _adopted = new HashSet<int>();
        private readonly object _gate = new object();

        /// <param name="listChildren">PIDs of the TIA Portal processes whose parent is this process.</param>
        /// <param name="terminate">Closes one of those processes.</param>
        public OwnPortalProcesses(Func<IReadOnlyCollection<int>> listChildren, Action<int> terminate)
        {
            _listChildren = listChildren;
            _terminate = terminate;
        }

        /// <summary>The real instance: asks Windows for the children of the current process.</summary>
        public static OwnPortalProcesses ForCurrentProcess()
        {
            var terminator = new ProcessTerminator();
            int self;
            using (var current = Process.GetCurrentProcess())
            {
                self = current.Id;
            }
            return new OwnPortalProcesses(() => ChildrenOf(self), terminator.Terminate);
        }

        /// <summary>The own TIA Portal processes that exist now, taken before an attempt starts.</summary>
        public IReadOnlyCollection<int> Snapshot() => _listChildren().ToList();

        /// <summary>Marks the process of a connection the engine uses: it is never closed here.</summary>
        public void MarkAdopted(int pid)
        {
            lock (_gate)
            {
                _adopted.Add(pid);
            }
        }

        /// <summary>
        /// Closes the own TIA Portal processes that appeared after <paramref name="before"/> and
        /// that no adopted connection uses, and returns their PIDs.
        /// </summary>
        public IReadOnlyCollection<int> CloseStartedSince(IReadOnlyCollection<int> before)
        {
            var closed = new List<int>();
            foreach (var pid in _listChildren())
            {
                bool inUse;
                lock (_gate)
                {
                    inUse = _adopted.Contains(pid);
                }
                if (inUse || before.Contains(pid))
                {
                    continue;
                }
                _terminate(pid);
                closed.Add(pid);
            }
            return closed;
        }

        private static IReadOnlyCollection<int> ChildrenOf(int parent)
        {
            var found = new List<int>();
            var query = $"SELECT ProcessId FROM Win32_Process WHERE ParentProcessId = {parent} AND Name = '{PortalProcessName}'";
            using (var searcher = new ManagementObjectSearcher(query))
            using (var results = searcher.Get())
            {
                foreach (ManagementBaseObject item in results)
                {
                    using (item)
                    {
                        found.Add(Convert.ToInt32(item["ProcessId"]));
                    }
                }
            }
            return found;
        }
    }
}
