using System.Text.Json;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Mcp;
using PlcMcp.Common.Projects;
using PlcMcp.Common.Session;

namespace PlcMcp.Logix;

/// <summary>
/// The MCP tools of mcp-logix and the project session they share: the project a call creates
/// stays open until another one replaces it or the server ends.
/// </summary>
public sealed class LogixTools : IAsyncDisposable
{
    private readonly Action<string> _log;
    private readonly ProjectLauncher _launcher = new();
    private readonly SessionSupervisor _supervisor;
    private readonly SdkEngine _engine = new();
    private IReadOnlyDictionary<string, ModuleTemplate>? _templates;

    private LogixTools(Action<string> log, IReadOnlyDictionary<string, ModuleTemplate>? templates)
    {
        _log = log;
        _templates = templates;
        _supervisor = PlatformSession.Create(_launcher, null, log);
    }

    /// <summary>
    /// The sample projects Studio 5000 installs, read at run time for the connection templates.
    /// <c>LOGIX_SAMPLES_DIR</c> overrides the default folder.
    /// </summary>
    public static string SamplesFolder =>
        Environment.GetEnvironmentVariable("LOGIX_SAMPLES_DIR") is { Length: > 0 } folder
            ? folder
            : @"C:\Users\Public\Documents\Studio 5000\Samples";

    /// <param name="log">Receives the log lines (English, no secrets).</param>
    /// <param name="templates">Connection templates; by default those of <see cref="SamplesFolder"/>.</param>
    public static LogixTools CreateDefault(
        Action<string> log, IReadOnlyDictionary<string, ModuleTemplate>? templates = null) =>
        new(log, templates);

    public ToolRegistry Registry()
    {
        var registry = new ToolRegistry();
        registry.Add(new ToolDefinition(
            "create_project",
            "Create a new Studio 5000 Logix Designer V38 project (.ACD) from a project_model: "
            + "controller, I/O modules, IP address and one alias tag per channel. Returns "
            + "project_path, created, not_created (with a manual instruction for the engineer) "
            + "and errors. It never overwrites an existing project. Do not use it to change a "
            + "project that exists.",
            ContractSchemas.ToolInput("create_project"),
            (arguments, _) => CreateProjectAsync(arguments)));
        registry.Add(new ToolDefinition(
            "compile_project",
            "Compile a Studio 5000 Logix Designer V38 project with the native compiler. Returns "
            + "success, errors and warnings in the common error format and elapsed_s. Studio 5000 "
            + "reports one error per build. Use it after create_project or after any change.",
            ContractSchemas.ToolInput("compile_project"),
            (arguments, _) => CompileProjectAsync(arguments)));
        registry.Add(new ToolDefinition(
            "import_block",
            "Create or replace an Add-On Instruction (AOI) in a Studio 5000 Logix Designer V38 "
            + "project from a neutral ladder_block; code translates it to L5X. Returns imported, "
            + "block_name, created and errors. With overwrite false it never replaces an existing "
            + "AOI. It does not call the AOI: use add_block_call, and compile_project to check it.",
            ContractSchemas.ToolInput("import_block"),
            (arguments, _) => ImportBlockAsync(arguments)));
        registry.Add(new ToolDefinition(
            "list_blocks",
            "List the programs, routines and Add-On Instructions of a Studio 5000 Logix Designer "
            + "V38 project: name, kind (program, routine, aoi) and language. Use it to see whether "
            + "an AOI or a routine exists before importing or calling it.",
            ContractSchemas.ToolInput("list_blocks"),
            (arguments, _) => ListBlocksAsync(arguments)));
        registry.Add(new ToolDefinition(
            "add_block_call",
            "Append one rung that calls an Add-On Instruction to a routine of a Studio 5000 Logix "
            + "Designer V38 project (for example MainRoutine) and create the tag of its instance. "
            + "The existing rungs are not changed. Every parameter of the AOI needs an argument. If "
            + "the project has no program, MainProgram, MainRoutine and a continuous task are "
            + "created. Returns added, network, created and errors.",
            ContractSchemas.ToolInput("add_block_call"),
            (arguments, _) => AddBlockCallAsync(arguments)));
        registry.Add(new ToolDefinition(
            "open_project_copy",
            "Copy an existing Studio 5000 Logix Designer V38 project of the engineer (.ACD) to the "
            + "working folder and open the copy. Returns opened, project_path (the copy: use it in "
            + "every later call), controller, blocks and errors. The original is never opened or "
            + "changed. A project of another version, protected or open in Studio 5000 is not "
            + "forced: the error says what the engineer has to do.",
            ContractSchemas.ToolInput("open_project_copy"),
            (arguments, _) => OpenProjectCopyAsync(arguments)));
        registry.Add(new ToolDefinition(
            "read_project",
            "Read the structure of a Studio 5000 Logix Designer V38 project: controller "
            + "(catalog_ref, firmware, ip), modules of the local chassis with their slot, tags with "
            + "their alias target and scope, and programs, routines and AOIs with their interface. "
            + "It changes nothing and returns no logic: use export_block for that. For a project "
            + "of the engineer, read the copy open_project_copy returned.",
            ContractSchemas.ToolInput("read_project"),
            (arguments, _) => ReadProjectAsync(arguments)));
        registry.Add(new ToolDefinition(
            "export_block",
            "Read the logic of one AOI or routine of a Studio 5000 Logix Designer V38 project, rung "
            + "by rung. A rung inside the neutral Ladder comes back converted; any other comes back "
            + "unsupported with the reason and its text, never approximated. block is the whole "
            + "ladder_block only for an AOI whose rungs were all converted. It changes nothing. "
            + "Give program when two programs have a routine of that name.",
            ContractSchemas.ToolInput("export_block"),
            (arguments, _) => ExportBlockAsync(arguments)));
        registry.Add(new ToolDefinition(
            "replace_network",
            LogixNetworkReplacer.Description,
            ContractSchemas.ToolInput("replace_network"),
            (arguments, _) => ReplaceNetworkAsync(arguments)));
        registry.Add(new ToolDefinition(
            "update_tags",
            LogixTagUpdater.Description,
            ContractSchemas.ToolInput("update_tags"),
            (arguments, _) => UpdateTagsAsync(arguments)));
        registry.Add(new ToolDefinition(
            "close_project",
            ProjectCloser.Description("Studio 5000 Logix Designer V38"),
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
        var closer = new ProjectCloser(ServerInfo.Platform, () => _engine.OpenProjectPath, _engine.SaveAndCloseAsync, _log);
        return ContractJson.Serialize(await closer.CloseAsync(input).ConfigureAwait(false));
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
        return ContractJson.Serialize(await new LogixNetworkReplacer(_engine, OpenSessionAsync, _log).ReplaceAsync(input).ConfigureAwait(false));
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
        _templates ??= ModuleTemplateReader.FromFolder(SamplesFolder);
        var creator = new LogixProjectCreator(_engine, _templates, OpenSessionAsync, _log);
        return ContractJson.Serialize(await creator.CreateAsync(read.Input).ConfigureAwait(false));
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
        var compiler = new LogixProjectCompiler(_engine, OpenSessionAsync, _supervisor.Begin, _log);
        return ContractJson.Serialize(await compiler.CompileAsync(input).ConfigureAwait(false));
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
        return ContractJson.Serialize(await BlockTools().ImportAsync(input).ConfigureAwait(false));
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
        return ContractJson.Serialize(await BlockTools().OpenCopyAsync(input).ConfigureAwait(false));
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
        return ContractJson.Serialize(await BlockTools().ListAsync(input).ConfigureAwait(false));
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
        return ContractJson.Serialize(await BlockTools().AddCallAsync(input).ConfigureAwait(false));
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
        return ContractJson.Serialize(await new LogixBlockExporter(_engine, OpenSessionAsync, _log).ExportAsync(input).ConfigureAwait(false));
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
        return ContractJson.Serialize(await new LogixTagUpdater(_engine, OpenSessionAsync, _log).UpdateAsync(input).ConfigureAwait(false));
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
        return ContractJson.Serialize(await new LogixProjectReader(_engine, OpenSessionAsync, _log).ReadAsync(input).ConfigureAwait(false));
    }

    private LogixBlockTools BlockTools() => new(_engine, OpenSessionAsync, _log);

    /// <summary>Block operations over the project these tools have open (C5).</summary>
    public ILogixBlockEngine Blocks => _engine;

    public async ValueTask DisposeAsync()
    {
        await _engine.DisposeAsync().ConfigureAwait(false);
        _supervisor.CloseOwned();
    }

    private Task<SessionOpenResult> OpenSessionAsync(Func<Task> open)
    {
        _launcher.Open = open;
        return _supervisor.OpenAsync();
    }
}
