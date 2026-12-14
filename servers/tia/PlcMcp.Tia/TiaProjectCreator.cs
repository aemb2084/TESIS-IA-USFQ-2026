using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security;
using System.Threading.Tasks;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Projects;
using PlcMcp.Common.Session;

namespace PlcMcp.Tia
{
    /// <summary>
    /// The operations of TIA Portal that <c>create_project</c> needs. The real implementation
    /// talks to Openness; tests use a simulated one.
    /// </summary>
    public interface ITiaEngine
    {
        /// <summary>Creates the project inside <paramref name="folder"/> and returns the path of its file.</summary>
        string CreateProject(string folder, string name);

        void CreateStation(string typeIdentifier, string plcName, string stationName);

        /// <summary>The type identifier of the newest installed version of an article, or null.</summary>
        string? ResolveType(string catalogRef);

        void PlugModule(int slot, string typeIdentifier, string name);

        /// <summary>First byte of the input or output address range of the module in a slot.</summary>
        int StartAddress(int slot, bool output);

        void ConnectIp(string subnetName, string ip);

        /// <summary>Sets the full-access password and protects the confidential data; false when the CPU offers neither.</summary>
        bool Protect(SecureString password);

        /// <summary>
        /// Leaves the CPU without protection: full access without password and confidential data
        /// not protected. False when the CPU offers no protection service.
        /// </summary>
        bool Unprotect();

        void CreateTagTable(string name);

        void CreateTag(string table, string name, string dataType, string address);

        void Save();
    }

    /// <summary>
    /// <c>create_project</c> of mcp-tia: runs the <see cref="TiaPlan"/> of a project_model. What
    /// TIA Portal cannot create goes to <c>not_created</c> with a manual instruction.
    ///
    /// The CPU is left without protection unless the environment gives a password: a new CPU of
    /// TIA Portal V20 asks for passwords the project does not have, and does not compile with
    /// them missing. The password is never written to the output or the log, and one TIA Portal
    /// rejects also leaves the CPU without protection, so that the project compiles.
    /// </summary>
    public sealed class TiaProjectCreator
    {
        public const string PasswordVariable = "PLC_TIA_CPU_PASSWORD";
        private const string Tool = "create_project";

        private readonly ITiaEngine _engine;
        private readonly Func<Task<SessionOpenResult>> _openSession;
        private readonly Func<string, string?> _environment;
        private readonly Action<string> _log;

        public TiaProjectCreator(
            ITiaEngine engine,
            Func<Task<SessionOpenResult>> openSession,
            Func<string, string?> environment,
            Action<string> log)
        {
            _engine = engine;
            _openSession = openSession;
            _environment = environment;
            _log = log;
        }

        public async Task<CreateProjectResult> CreateAsync(CreateProjectInput input)
        {
            var model = input.ProjectModel;
            var result = new CreateProjectResult();

            var existing = ProjectTarget.FindExisting(Platforms.Tia, input.WorkDir, model.ProjectName);
            if (existing != null)
            {
                Log($"refused, a project already exists at {existing}");
                result.Errors.Add(ProjectErrors.AlreadyExists(Platforms.Tia, existing));
                return result;
            }

            var session = await _openSession().ConfigureAwait(false);
            if (!session.Connected)
            {
                Log("the session with TIA Portal did not open");
                result.Errors.Add(ProjectOpenFailures.Error(Platforms.Tia, session.LastFailure, session.Message));
                return result;
            }

            var failedSlots = new HashSet<int>();
            var tags = 0;
            var tagTable = false;
            foreach (var step in TiaPlan.Build(model))
            {
                switch (step.Kind)
                {
                    case TiaStepKind.CreateProject:
                        Directory.CreateDirectory(input.WorkDir);
                        if (!Fatal(result, "crear el proyecto", () => result.ProjectPath = _engine.CreateProject(input.WorkDir, step.Name)))
                        {
                            result.ProjectPath = null;
                            return result;
                        }
                        result.Created.Add("project:" + step.Name);
                        break;

                    case TiaStepKind.CreateStation:
                        if (!Fatal(result, "insertar la CPU", () => _engine.CreateStation(step.TypeIdentifier!, step.Name, TiaPlan.StationName)))
                        {
                            TrySave();
                            return result;
                        }
                        result.Created.Add("controller:" + step.CatalogRef);
                        break;

                    case TiaStepKind.PlugModule:
                        PlugModule(result, model, step, failedSlots);
                        break;

                    case TiaStepKind.ConnectIp:
                        if (Attempt(() => _engine.ConnectIp(step.Name, step.Ip), out var ipError))
                        {
                            result.Created.Add("ip:" + step.Ip);
                        }
                        else
                        {
                            result.NotCreated.Add(Manual("ip:" + step.Ip, Messages.IpNotSet(step.Ip), ipError));
                        }
                        break;

                    case TiaStepKind.Protect:
                        Protect(result);
                        break;

                    case TiaStepKind.CreateTagTable:
                        tagTable = Attempt(() => _engine.CreateTagTable(step.Name), out var tableError);
                        if (!tagTable)
                        {
                            var pending = model.Tags.Count(tag => !failedSlots.Contains(tag.Slot));
                            result.NotCreated.Add(Manual("tags:" + pending, Messages.TagsNotCreated(pending), tableError));
                        }
                        break;

                    case TiaStepKind.CreateTag:
                        if (tagTable && !failedSlots.Contains(step.Slot) && CreateTag(result, step))
                        {
                            tags++;
                        }
                        break;

                    case TiaStepKind.Save:
                        result.Created.Add("tags:" + tags);
                        Fatal(result, "guardar el proyecto", () => _engine.Save());
                        break;

                    default:
                        throw new InvalidOperationException("Unknown plan step " + step.Kind);
                }
            }
            Log($"done: {result.Created.Count} created, {result.NotCreated.Count} not created, {result.Errors.Count} errors");
            return result;
        }

        private void PlugModule(CreateProjectResult result, ProjectModel model, TiaStep step, HashSet<int> failedSlots)
        {
            var item = $"module:{step.Slot}:{step.CatalogRef}";
            var itsTags = model.Tags.Where(tag => tag.Slot == step.Slot).Select(tag => tag.Name).ToList();
            string? type = null;
            if (!Attempt(() => type = step.TypeIdentifier ?? _engine.ResolveType(step.CatalogRef), out var lookupError) || type == null)
            {
                failedSlots.Add(step.Slot);
                Log($"module {step.CatalogRef} of slot {step.Slot} is not in the installed catalog");
                result.NotCreated.Add(Manual(item, Messages.ModuleNotInCatalog(step.CatalogRef, step.Slot, itsTags), lookupError));
                return;
            }
            if (Attempt(() => _engine.PlugModule(step.Slot, type, step.Name), out var plugError))
            {
                result.Created.Add(item);
                return;
            }
            failedSlots.Add(step.Slot);
            Log($"module {step.CatalogRef} was rejected in slot {step.Slot}: {plugError}");
            result.NotCreated.Add(Manual(item, Messages.ModuleNotCreated(step.CatalogRef, step.Slot, itsTags), plugError));
        }

        private void Protect(CreateProjectResult result)
        {
            const string item = "protection:cpu";
            var text = _environment(PasswordVariable);
            if (string.IsNullOrEmpty(text))
            {
                Log($"{PasswordVariable} is not set: the CPU is left without protection");
                Unprotect(result, Messages.ProtectionOff(PasswordVariable), null);
                return;
            }
            using (var password = new SecureString())
            {
                foreach (var character in text!)
                {
                    password.AppendChar(character);
                }
                password.MakeReadOnly();
                var offered = false;
                if (!Attempt(() => offered = _engine.Protect(password), out var error))
                {
                    // The text of Openness is kept for the engineer, with the password masked in
                    // case the platform ever echoes it.
                    var original = error!.Replace(text, "***");
                    Log("the CPU protection could not be set, the CPU is left without protection: " + original);
                    Unprotect(result, Messages.ProtectionRejected(), original);
                    return;
                }
                if (!offered)
                {
                    Log("the CPU offers no protection service");
                    result.NotCreated.Add(Manual(item, Messages.ProtectionNotAvailable(), null));
                    return;
                }
            }
            result.Created.Add(item);
        }

        /// <summary>
        /// Removes the default protection of the CPU and reports it under <c>protection:cpu</c>
        /// with <paramref name="instruction"/>; when Openness refuses, the manual step says so.
        /// </summary>
        private void Unprotect(CreateProjectResult result, string instruction, string? original)
        {
            const string item = "protection:cpu";
            var offered = false;
            if (!Attempt(() => offered = _engine.Unprotect(), out var error))
            {
                Log("the CPU protection could not be removed: " + error);
                var both = original == null ? error : original + " | " + error;
                result.NotCreated.Add(Manual(item, Messages.ProtectionNotRemoved(), both));
                return;
            }
            result.NotCreated.Add(offered
                ? Manual(item, instruction, original)
                : Manual(item, Messages.ProtectionNotAvailable(), original));
        }

        private bool CreateTag(CreateProjectResult result, TiaStep step)
        {
            if (Attempt(
                    () =>
                    {
                        var start = _engine.StartAddress(step.Slot, TiaAddress.IsOutput(step.SignalKind));
                        var address = TiaAddress.Format(step.SignalKind, start, step.Channel);
                        _engine.CreateTag(TiaPlan.TagTableName, step.Name, TiaAddress.DataType(step.SignalKind), address);
                    },
                    out var error))
            {
                return true;
            }
            result.NotCreated.Add(Manual("tag:" + step.Name, Messages.TagNotCreated(step.Name, step.Slot, step.Channel), error));
            return false;
        }

        private bool Fatal(CreateProjectResult result, string step, Action action)
        {
            if (Attempt(action, out var error))
            {
                return true;
            }
            Log($"step failed: {step}: {error}");
            result.Errors.Add(ProjectErrors.Other(Platforms.Tia, Messages.StepFailed(step), error ?? ""));
            return false;
        }

        private void TrySave() => Attempt(() => _engine.Save(), out _);

        private static bool Attempt(Action action, out string? error)
        {
            try
            {
                action();
                error = null;
                return true;
            }
            catch (Exception failure)
            {
                error = failure.GetType().Name + ": " + failure.Message.Replace("\r", " ").Replace("\n", " ").Trim();
                return false;
            }
        }

        private static NotCreatedItem Manual(string item, string instruction, string? original) =>
            new NotCreatedItem { Item = item, ManualInstruction = instruction, OriginalMessage = original };

        private void Log(string line) => _log($"[{Platforms.Tia}] {Tool}: {line}");
    }
}
