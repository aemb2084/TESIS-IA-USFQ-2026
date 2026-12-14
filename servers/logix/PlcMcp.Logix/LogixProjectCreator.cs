using System.Globalization;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Projects;
using PlcMcp.Common.Session;

namespace PlcMcp.Logix;

/// <summary>Outcome of one partial import.</summary>
public sealed class LogixImportResult
{
    private LogixImportResult(bool ok, string originalMessage)
    {
        Ok = ok;
        OriginalMessage = originalMessage;
    }

    public static LogixImportResult Success { get; } = new(true, "");

    public bool Ok { get; }

    /// <summary>The manufacturer's text when the import failed.</summary>
    public string OriginalMessage { get; }

    public static LogixImportResult Failed(string originalMessage) => new(false, originalMessage);
}

/// <summary>
/// The operations of Studio 5000 that <c>create_project</c> needs. The real implementation
/// talks to the Logix Designer SDK; tests use a simulated one.
/// </summary>
public interface ILogixEngine
{
    /// <summary>Creates the <c>.ACD</c> and leaves it open.</summary>
    Task CreateAsync(string acdPath, string processor, int majorRevision, string name);

    /// <summary>L5X text that holds the controller module (<c>Local</c>) of the open project.</summary>
    Task<string> ExportAsync();

    /// <summary>Partial import of L5X content under an XPath of the open project.</summary>
    Task<LogixImportResult> ImportAsync(string xPath, string l5x);

    Task SaveAsync();
}

/// <summary>
/// <c>create_project</c> of mcp-logix by path 2: a new project plus one partial import per
/// module, so that a module the installed catalog does not know is named and the rest is kept
/// (TESIS-IA, evidence 0043). What the platform rejects goes to <c>not_created</c>.
/// </summary>
public sealed class LogixProjectCreator
{
    private const string Tool = "create_project";
    private const string ModulesPath = "Controller/Modules";
    private const string TagsPath = "Controller/Tags";

    private readonly ILogixEngine _engine;
    private readonly IReadOnlyDictionary<string, ModuleTemplate> _templates;
    private readonly Func<Func<Task>, Task<SessionOpenResult>> _openSession;
    private readonly Action<string> _log;

    /// <param name="openSession">
    /// Runs the action that creates and opens the project under the session supervisor (time
    /// limit and retries) and reports whether the session is connected.
    /// </param>
    public LogixProjectCreator(
        ILogixEngine engine,
        IReadOnlyDictionary<string, ModuleTemplate> templates,
        Func<Func<Task>, Task<SessionOpenResult>> openSession,
        Action<string> log)
    {
        _engine = engine;
        _templates = templates;
        _openSession = openSession;
        _log = log;
    }

    public async Task<CreateProjectResult> CreateAsync(CreateProjectInput input)
    {
        var model = input.ProjectModel;
        var result = new CreateProjectResult();

        var existing = ProjectTarget.FindExisting(Platforms.Logix, input.WorkDir, model.ProjectName);
        if (existing != null)
        {
            Log($"refused, a project already exists at {existing}");
            result.Errors.Add(ProjectErrors.AlreadyExists(Platforms.Logix, existing));
            return result;
        }
        if (!int.TryParse(model.Controller.Firmware, NumberStyles.Integer, CultureInfo.InvariantCulture, out var major))
        {
            result.Errors.Add(ProjectErrors.Other(Platforms.Logix, Messages.InvalidInput("controller.firmware")));
            return result;
        }

        Directory.CreateDirectory(input.WorkDir);
        var path = ProjectTarget.PathFor(Platforms.Logix, input.WorkDir, model.ProjectName);
        var session = await _openSession(
            () => _engine.CreateAsync(path, model.Controller.CatalogRef, major, model.ProjectName)).ConfigureAwait(false);
        if (!session.Connected)
        {
            Log("the session with Studio 5000 did not open");
            result.Errors.Add(ProjectOpenFailures.Error(Platforms.Logix, session.LastFailure, session.Message));
            return result;
        }
        result.ProjectPath = path;
        result.Created.Add("project:" + model.ProjectName);
        result.Created.Add("controller:" + model.Controller.CatalogRef);

        var created = new Dictionary<int, ModuleTemplate>();
        foreach (var module in model.Modules)
        {
            var item = $"module:{module.Slot}:{module.CatalogRef}";
            var itsTags = model.Tags.Where(tag => tag.Slot == module.Slot).Select(tag => tag.Name).ToList();
            if (!_templates.TryGetValue(module.CatalogRef, out var template))
            {
                Log($"no connection template for {module.CatalogRef} of slot {module.Slot}");
                result.NotCreated.Add(Manual(item, Messages.ModuleWithoutTemplate(module.CatalogRef, module.Slot, itsTags), null));
                continue;
            }
            var import = await _engine.ImportAsync(ModulesPath, L5xWriter.ModuleImport(module, template)).ConfigureAwait(false);
            if (!import.Ok)
            {
                Log($"module {module.CatalogRef} was rejected in slot {module.Slot}: {import.OriginalMessage}");
                result.NotCreated.Add(Manual(item, Messages.ModuleNotCreated(module.CatalogRef, module.Slot, itsTags), import.OriginalMessage));
                continue;
            }
            created[module.Slot] = template;
            result.Created.Add(item);
        }

        result.Created.Add("tags:" + await ImportTagsAsync(model, created, result).ConfigureAwait(false));

        var ip = model.Controller.Ip;
        try
        {
            var controller = L5xWriter.ControllerImport(await _engine.ExportAsync().ConfigureAwait(false), ip);
            var import = await _engine.ImportAsync(ModulesPath, controller).ConfigureAwait(false);
            if (import.Ok)
            {
                result.Created.Add("ip:" + ip);
            }
            else
            {
                result.NotCreated.Add(Manual("ip:" + ip, Messages.IpNotSet(ip), import.OriginalMessage));
            }
        }
        catch (InvalidDataException error)
        {
            result.NotCreated.Add(Manual("ip:" + ip, Messages.IpNotSet(ip), error.Message));
        }

        await _engine.SaveAsync().ConfigureAwait(false);
        Log($"done: {result.Created.Count} created, {result.NotCreated.Count} not created, {result.Errors.Count} errors");
        return result;
    }

    private async Task<int> ImportTagsAsync(
        ProjectModel model, Dictionary<int, ModuleTemplate> modules, CreateProjectResult result)
    {
        var aliases = new List<TagAlias>();
        foreach (var tag in model.Tags)
        {
            if (!modules.TryGetValue(tag.Slot, out var template))
            {
                continue; // already named in the manual instruction of its module
            }
            var target = AliasForms.For(template, tag.Kind, tag.Slot, tag.Channel);
            if (target == null)
            {
                result.NotCreated.Add(Manual("tag:" + tag.Name, Messages.TagNotCreated(tag.Name, tag.Slot, tag.Channel), null));
                continue;
            }
            aliases.Add(new TagAlias(tag.Name, target, tag.Kind));
        }
        if (aliases.Count == 0)
        {
            return 0;
        }
        var batch = await _engine.ImportAsync(TagsPath, L5xWriter.TagsImport(aliases)).ConfigureAwait(false);
        if (batch.Ok)
        {
            return aliases.Count;
        }
        // The batch was rejected as a whole: one tag per import names the ones that fail.
        Log($"the tag batch was rejected ({batch.OriginalMessage}); importing one tag at a time");
        var imported = 0;
        foreach (var alias in aliases)
        {
            var single = await _engine.ImportAsync(TagsPath, L5xWriter.TagsImport([alias])).ConfigureAwait(false);
            if (single.Ok)
            {
                imported++;
                continue;
            }
            var tag = model.Tags.First(candidate => candidate.Name == alias.Name);
            result.NotCreated.Add(Manual("tag:" + alias.Name, Messages.TagNotCreated(tag.Name, tag.Slot, tag.Channel), single.OriginalMessage));
        }
        return imported;
    }

    private static NotCreatedItem Manual(string item, string instruction, string? original) =>
        new() { Item = item, ManualInstruction = instruction, OriginalMessage = original };

    private void Log(string line) => _log($"[{Platforms.Logix}] {Tool}: {line}");
}
