using System;
using System.Runtime.CompilerServices;
using System.Text.Json;
using System.Threading.Tasks;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Mcp;
using PlcMcp.Common.Projects;
using PlcMcp.Common.Session;

namespace PlcMcp.Tia
{
    /// <summary>
    /// The MCP tools of mcp-tia and the session they share: TIA Portal is opened on the first
    /// call that needs it and stays open until the server ends.
    /// </summary>
    public sealed class TiaTools : IDisposable
    {
        private readonly OpennessHolder _holder;
        private readonly Action<string> _log;

        private TiaTools(OpennessHolder holder, Action<string> log)
        {
            _holder = holder;
            _log = log;
        }

        /// <summary>
        /// Builds the tools over the installed TIA Portal V20. The assembly resolver is installed
        /// first, in a method that mentions no Openness type.
        /// </summary>
        public static TiaTools CreateDefault(Action<string> log)
        {
            OpennessResolver.Install();
            return new TiaTools(OpennessHolder.Create(log), log);
        }

        public ToolRegistry Registry()
        {
            var registry = new ToolRegistry();
            registry.Add(new ToolDefinition(
                "create_project",
                "Create a new TIA Portal V20 project from a project_model: CPU, I/O modules, IP "
                + "address and one tag per channel. The CPU is left without access protection unless "
                + "the server has a CPU password. Returns project_path, created, not_created (with a "
                + "manual instruction for the engineer) and errors. It never overwrites an existing "
                + "project. Do not use it to change a project that exists.",
                ContractSchemas.ToolInput("create_project"),
                (arguments, _) => CreateProjectAsync(arguments)));
            registry.Add(new ToolDefinition(
                "compile_project",
                "Compile a TIA Portal V20 project with the native compiler. Returns success, errors "
                + "and warnings in the common error format (platform, location, kind, message, "
                + "original_message) and elapsed_s. Use it after create_project or after any change.",
                ContractSchemas.ToolInput("compile_project"),
                (arguments, _) => CompileProjectAsync(arguments)));
            registry.Add(new ToolDefinition(
                "import_block",
                "Create or replace a function block (FB) in a TIA Portal V20 project from a neutral "
                + "ladder_block; code translates it to SimaticML. Returns imported, block_name, created "
                + "and errors. With overwrite false it never replaces an existing block. It does not "
                + "call the block: use add_block_call, and compile_project to check it.",
                ContractSchemas.ToolInput("import_block"),
                (arguments, _) => ImportBlockAsync(arguments)));
            registry.Add(new ToolDefinition(
                "list_blocks",
                "List the blocks of a TIA Portal V20 project: name, kind (program for OBs, "
                + "function_block, function, data_block) and language. Use it to see whether a block "
                + "exists before importing or calling it.",
                ContractSchemas.ToolInput("list_blocks"),
                (arguments, _) => ListBlocksAsync(arguments)));
            registry.Add(new ToolDefinition(
                "add_block_call",
                "Append one network that calls a function block to a block of a TIA Portal V20 "
                + "project (for example Main) and create its instance DB. The existing networks are "
                + "not changed. Returns added, network, created and errors. The program must compile: "
                + "its compiler errors come back instead. Do not use it to edit existing networks.",
                ContractSchemas.ToolInput("add_block_call"),
                (arguments, _) => AddBlockCallAsync(arguments)));
            registry.Add(new ToolDefinition(
                "open_project_copy",
                "Copy an existing TIA Portal V20 project of the engineer (.ap20) to the working "
                + "folder and open the copy. Returns opened, project_path (the copy: use it in every "
                + "later call), controller, blocks and errors. The original is never opened or "
                + "changed. A project of another version, protected or open in TIA Portal is not "
                + "forced: the error says what the engineer has to do.",
                ContractSchemas.ToolInput("open_project_copy"),
                (arguments, _) => OpenProjectCopyAsync(arguments)));
            registry.Add(new ToolDefinition(
                "read_project",
                "Read the structure of a TIA Portal V20 project: controller (catalog_ref, firmware, "
                + "ip), modules with their slot, tags with their address, and blocks with their "
                + "interface. It changes nothing and returns no logic: use export_block for that. A "
                + "block that does not compile comes back without interface and with a note. For a "
                + "project of the engineer, read the copy open_project_copy returned.",
                ContractSchemas.ToolInput("read_project"),
                (arguments, _) => ReadProjectAsync(arguments)));
            registry.Add(new ToolDefinition(
                "export_block",
                "Read the logic of one FB, FC or OB of a TIA Portal V20 project, network by network. "
                + "A network inside the neutral Ladder comes back converted; any other comes back "
                + "unsupported with the reason and its XML or SCL text, never approximated. block is "
                + "the whole ladder_block only when everything was converted. It changes nothing. The "
                + "block must compile: call compile_project first on a copy of an existing project.",
                ContractSchemas.ToolInput("export_block"),
                (arguments, _) => ExportBlockAsync(arguments)));
            registry.Add(new ToolDefinition(
                "replace_network",
                TiaNetworkReplacer.Description,
                ContractSchemas.ToolInput("replace_network"),
                (arguments, _) => ReplaceNetworkAsync(arguments)));
            registry.Add(new ToolDefinition(
                "update_tags",
                TiaTagUpdater.Description,
                ContractSchemas.ToolInput("update_tags"),
                (arguments, _) => UpdateTagsAsync(arguments)));
            registry.Add(new ToolDefinition(
                "close_project",
                ProjectCloser.Description("TIA Portal V20"),
                ContractSchemas.ToolInput("close_project"),
                (arguments, _) => CloseProjectAsync(arguments)));
            return registry;
        }

        public async Task<string> CloseProjectAsync(JsonElement arguments)
        {
            var input = BlockToolInputs.Read<CloseProjectInput>(arguments, ServerInfo.Platform, out var error);
            if (input == null)
            {
                var invalid = new CloseProjectResult();
                invalid.Errors.Add(error!);
                return ContractJson.Serialize(invalid);
            }
            return ContractJson.Serialize(await _holder.Closer(_log).CloseAsync(input).ConfigureAwait(false));
        }

        public async Task<string> UpdateTagsAsync(JsonElement arguments)
        {
            var input = BlockToolInputs.Read<UpdateTagsInput>(arguments, ServerInfo.Platform, out var error);
            if (input == null)
            {
                var invalid = new UpdateTagsResult();
                invalid.Errors.Add(error!);
                return ContractJson.Serialize(invalid);
            }
            return ContractJson.Serialize(await _holder.TagUpdater(_log).UpdateAsync(input).ConfigureAwait(false));
        }

        public async Task<string> ReplaceNetworkAsync(JsonElement arguments)
        {
            var input = BlockToolInputs.Read<ReplaceNetworkInput>(arguments, ServerInfo.Platform, out var error);
            if (input == null)
            {
                var invalid = new ReplaceNetworkResult();
                invalid.Errors.Add(error!);
                return ContractJson.Serialize(invalid);
            }
            return ContractJson.Serialize(await _holder.NetworkReplacer(_log).ReplaceAsync(input).ConfigureAwait(false));
        }

        public async Task<string> ExportBlockAsync(JsonElement arguments)
        {
            var input = BlockToolInputs.Read<ExportBlockInput>(arguments, ServerInfo.Platform, out var error);
            if (input == null)
            {
                var invalid = new ExportBlockResult();
                invalid.Errors.Add(error!);
                return ContractJson.Serialize(invalid);
            }
            return ContractJson.Serialize(await _holder.BlockExporter(_log).ExportAsync(input).ConfigureAwait(false));
        }

        public async Task<string> ReadProjectAsync(JsonElement arguments)
        {
            var input = BlockToolInputs.Read<ReadProjectInput>(arguments, ServerInfo.Platform, out var error);
            if (input == null)
            {
                var invalid = new ReadProjectResult();
                invalid.Errors.Add(error!);
                return ContractJson.Serialize(invalid);
            }
            return ContractJson.Serialize(await _holder.ProjectReader(_log).ReadAsync(input).ConfigureAwait(false));
        }

        public async Task<string> CreateProjectAsync(JsonElement arguments)
        {
            var read = CreateProjectInputReader.Read(arguments, ServerInfo.Platform);
            if (read.Input == null)
            {
                var invalid = new CreateProjectResult();
                invalid.Errors.AddRange(read.Errors);
                return ContractJson.Serialize(invalid);
            }
            var result = await _holder.CreateAsync(read.Input, _log).ConfigureAwait(false);
            return ContractJson.Serialize(result);
        }

        public async Task<string> CompileProjectAsync(JsonElement arguments)
        {
            CompileProjectInput input;
            try
            {
                input = ContractJson.Deserialize<CompileProjectInput>(arguments.GetRawText());
            }
            catch (JsonException error)
            {
                var invalid = new CompileProjectResult();
                invalid.Errors.Add(ProjectErrors.Other(ServerInfo.Platform, PlcMcp.Common.Messages.InvalidInput(error.Message)));
                return ContractJson.Serialize(invalid);
            }
            return ContractJson.Serialize(await _holder.CompileAsync(input, _log).ConfigureAwait(false));
        }

        public async Task<string> ImportBlockAsync(JsonElement arguments)
        {
            var input = BlockToolInputs.Read<ImportBlockInput>(arguments, ServerInfo.Platform, out var error);
            if (input == null)
            {
                var invalid = new ImportBlockResult();
                invalid.Errors.Add(error!);
                return ContractJson.Serialize(invalid);
            }
            return ContractJson.Serialize(await _holder.BlockTools(_log).ImportAsync(input).ConfigureAwait(false));
        }

        public async Task<string> OpenProjectCopyAsync(JsonElement arguments)
        {
            var input = BlockToolInputs.Read<OpenProjectCopyInput>(arguments, ServerInfo.Platform, out var error);
            if (input == null)
            {
                var invalid = new OpenProjectCopyResult();
                invalid.Errors.Add(error!);
                return ContractJson.Serialize(invalid);
            }
            return ContractJson.Serialize(await _holder.BlockTools(_log).OpenCopyAsync(input).ConfigureAwait(false));
        }

        public async Task<string> ListBlocksAsync(JsonElement arguments)
        {
            var input = BlockToolInputs.Read<ListBlocksInput>(arguments, ServerInfo.Platform, out var error);
            if (input == null)
            {
                var invalid = new ListBlocksResult();
                invalid.Errors.Add(error!);
                return ContractJson.Serialize(invalid);
            }
            return ContractJson.Serialize(await _holder.BlockTools(_log).ListAsync(input).ConfigureAwait(false));
        }

        public async Task<string> AddBlockCallAsync(JsonElement arguments)
        {
            var input = BlockToolInputs.Read<AddBlockCallInput>(arguments, ServerInfo.Platform, out var error);
            if (input == null)
            {
                var invalid = new AddBlockCallResult();
                invalid.Errors.Add(error!);
                return ContractJson.Serialize(invalid);
            }
            return ContractJson.Serialize(await _holder.BlockTools(_log).AddCallAsync(input).ConfigureAwait(false));
        }

        /// <summary>Block operations over the session of these tools (C5).</summary>
        public ITiaBlockEngine Blocks => _holder.Blocks;

        /// <summary>Read operations over the session of these tools (C2).</summary>
        public ITiaReadEngine Reader => _holder.Reader;

        public void Dispose() => _holder.Dispose();
    }

    /// <summary>
    /// Keeps every Openness type out of <see cref="TiaTools"/>, so that creating the tools does
    /// not load Siemens.Engineering before the resolver is installed.
    /// </summary>
    internal sealed class OpennessHolder : IDisposable
    {
        private readonly OpennessEngine _engine = new OpennessEngine();
        private readonly SessionSupervisor _supervisor;

        private OpennessHolder(Action<string> log) =>
            _supervisor = PlatformSession.Create(
                new OpennessLauncher(_engine, OwnPortalProcesses.ForCurrentProcess(), log), null, log);

        public ITiaBlockEngine Blocks => _engine;

        public ITiaReadEngine Reader => _engine;

        [MethodImpl(MethodImplOptions.NoInlining)]
        public static OpennessHolder Create(Action<string> log) => new OpennessHolder(log);

        public Task<CreateProjectResult> CreateAsync(CreateProjectInput input, Action<string> log) =>
            new TiaProjectCreator(_engine, OpenSessionAsync, Environment.GetEnvironmentVariable, log).CreateAsync(input);

        public Task<CompileProjectResult> CompileAsync(CompileProjectInput input, Action<string> log) =>
            new TiaProjectCompiler(_engine, OpenSessionAsync, _supervisor.Begin, log).CompileAsync(input);

        public TiaBlockExporter BlockExporter(Action<string> log) =>
            new TiaBlockExporter(_engine, OpenSessionAsync, log);

        public TiaNetworkReplacer NetworkReplacer(Action<string> log) =>
            new TiaNetworkReplacer(_engine, OpenSessionAsync, log);

        public TiaTagUpdater TagUpdater(Action<string> log) =>
            new TiaTagUpdater(_engine, OpenSessionAsync, log);

        public TiaProjectReader ProjectReader(Action<string> log) =>
            new TiaProjectReader(_engine, _engine, OpenSessionAsync, log);

        public TiaBlockTools BlockTools(Action<string> log) =>
            new TiaBlockTools(_engine, _engine, OpenSessionAsync, log);

        /// <summary>Closing never opens a session: without TIA Portal there is no open project.</summary>
        public ProjectCloser Closer(Action<string> log) =>
            new ProjectCloser(
                ServerInfo.Platform,
                () => _engine.IsConnected ? _engine.OpenProjectPath : null,
                () =>
                {
                    _engine.SaveAndClose();
                    return Task.CompletedTask;
                },
                log);

        public void Dispose()
        {
            _engine.Dispose();
            // Portal.Dispose() ends the process this server started; if it is still alive, it is
            // closed by PID. Only PIDs the supervisor registered are ever closed.
            _supervisor.CloseOwned();
        }

        private Task<SessionOpenResult> OpenSessionAsync() =>
            _supervisor.State == SessionStates.Connected && _engine.IsConnected
                ? Task.FromResult(new SessionOpenResult(true, 0, ""))
                : _supervisor.OpenAsync();
    }
}
