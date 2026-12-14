using System.Globalization;
using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Projects;
using PlcMcp.Common.Session;

namespace PlcMcp.Logix;

/// <summary>
/// <c>read_project</c> of mcp-logix: controller, modules, tags and programs, routines and AOIs
/// with their interface. Everything comes from partial exports of the open project (measured in
/// TESIS-TASK-C2-FACTIBILIDAD); nothing is imported or saved. What cannot be read comes back in
/// the common error format, never as a partial structure.
/// </summary>
public sealed class LogixProjectReader
{
    private const string Platform = Platforms.Logix;
    private const string ModulesPath = "Controller/Modules";
    private const string TagsPath = "Controller/Tags";
    private const string ProgramsPath = "Controller/Programs";
    private const string AoisPath = "Controller/AddOnInstructionDefinitions";

    // Studio 5000 adds these two parameters to every AOI; they are not the engineer's.
    private static readonly string[] BuiltInParameters = ["EnableIn", "EnableOut"];

    private readonly ILogixBlockEngine _engine;
    private readonly Func<Func<Task>, Task<SessionOpenResult>> _openSession;
    private readonly Action<string> _log;

    public LogixProjectReader(
        ILogixBlockEngine engine,
        Func<Func<Task>, Task<SessionOpenResult>> openSession,
        Action<string> log)
    {
        _engine = engine;
        _openSession = openSession;
        _log = log;
    }

    public async Task<ReadProjectResult> ReadAsync(ReadProjectInput input)
    {
        var result = new ReadProjectResult();
        var wrong = BlockToolInputs.Check(Platform, input.Platform, input.ProjectPath);
        if (wrong != null)
        {
            result.Errors.Add(wrong);
            return result;
        }
        try
        {
            var session = await _openSession(() => _engine.EnsureOpenAsync(input.ProjectPath)).ConfigureAwait(false);
            if (!session.Connected)
            {
                // The session of mcp-logix is opening the project. When the SDK answered with an
                // error of its own, the project is what failed, not the session (measured).
                var rejected = session.LastFailure.Contains("OperationFailedException", StringComparison.Ordinal);
                var message = rejected || string.IsNullOrEmpty(session.Message) ? Messages.ProjectNotRead(Platform) : session.Message;
                result.Errors.Add(ProjectOpenFailures.Error(Platform, session.LastFailure, message));
                return result;
            }
            await ReadHardware(result).ConfigureAwait(false);
            var programs = await Collection(ProgramsPath).ConfigureAwait(false);
            await ReadTags(result, programs).ConfigureAwait(false);
            await ReadBlocks(result, programs).ConfigureAwait(false);
        }
        catch (Exception error) when (error is not OutOfMemoryException)
        {
            result = new ReadProjectResult();
            result.Errors.Add(ProjectOpenFailures.Error(Platform, BlockToolInputs.OneLine(error), Messages.ProjectNotRead(Platform)));
        }
        _log($"[{Platform}] read_project: {result.Modules.Count} modules, {result.Tags.Count} tags, {result.Blocks.Count} blocks, {result.Errors.Count} errors");
        return result;
    }

    private async Task ReadHardware(ReadProjectResult result)
    {
        var document = XDocument.Parse(await _engine.ExportAsync(ModulesPath).ConfigureAwait(false));
        var modules = Target(document, "Modules").Elements("Module").ToList();
        // The controller attributes do not come in a partial export: its catalog number, its
        // revision and its IP address are those of the module called Local.
        var local = modules.FirstOrDefault(module => Same(Name(module), "Local"));
        var ethernet = (string?)local?.Descendants("Port")
            .FirstOrDefault(port => (string?)port.Attribute("Type") == "Ethernet")?.Attribute("Address");
        result.Controller = new ControllerInfo
        {
            Name = (string?)document.Root?.Element("Controller")?.Attribute("Name") ?? "",
            CatalogRef = (string?)local?.Attribute("CatalogNumber") ?? "",
            Firmware = (string?)local?.Attribute("Major") ?? "",
            Ip = string.IsNullOrEmpty(ethernet) ? null : ethernet,
        };
        foreach (var module in modules.Where(module => module != local))
        {
            // A module of the local chassis hangs from the backplane (ICP) at its slot.
            var slot = (string?)module.Descendants("Port").FirstOrDefault(port =>
                (string?)port.Attribute("Type") == "ICP" && (string?)port.Attribute("Upstream") == "true")?.Attribute("Address");
            if (int.TryParse(slot, NumberStyles.None, CultureInfo.InvariantCulture, out var number))
            {
                result.Modules.Add(new ModuleInfo { Slot = number, CatalogRef = (string?)module.Attribute("CatalogNumber") ?? "", Name = Name(module) });
            }
        }
        result.Modules.Sort((left, right) => left.Slot.CompareTo(right.Slot));
    }

    private async Task ReadTags(ReadProjectResult result, XElement programs)
    {
        foreach (var tag in (await Collection(TagsPath).ConfigureAwait(false)).Elements("Tag"))
        {
            // Local:1:I and the like are defined by the modules, not by the engineer.
            if (!Name(tag).Contains(':'))
            {
                result.Tags.Add(Tag(tag, TagScopes.Controller));
            }
        }
        foreach (var program in programs.Elements("Program"))
        {
            result.Tags.AddRange(program.Elements("Tags").Elements("Tag").Select(tag => Tag(tag, Name(program))));
        }
    }

    private async Task ReadBlocks(ReadProjectResult result, XElement programs)
    {
        foreach (var program in programs.Elements("Program"))
        {
            result.Blocks.Add(new BlockStructure { Name = Name(program), Kind = BlockKinds.Program, Language = "" });
            foreach (var routine in program.Elements("Routines").Elements("Routine"))
            {
                result.Blocks.Add(new BlockStructure
                {
                    Name = Name(routine),
                    Kind = BlockKinds.Routine,
                    Language = (string?)routine.Attribute("Type") ?? "",
                    Program = Name(program),
                });
            }
        }
        foreach (var aoi in (await Collection(AoisPath).ConfigureAwait(false)).Elements("AddOnInstructionDefinition"))
        {
            result.Blocks.Add(new BlockStructure
            {
                Name = Name(aoi),
                Kind = BlockKinds.Aoi,
                Language = (string?)aoi.Elements("Routines").Elements("Routine").FirstOrDefault()?.Attribute("Type") ?? "",
                Interface = Interface(aoi),
            });
        }
    }

    /// <summary>
    /// Parameters by usage (InOut with the inputs), without the two Studio 5000 adds, and the
    /// local tags as statics.
    /// </summary>
    public static BlockInterface Interface(XElement aoi)
    {
        var result = new BlockInterface();
        foreach (var parameter in aoi.Elements("Parameters").Elements("Parameter"))
        {
            if (BuiltInParameters.Contains(Name(parameter), StringComparer.OrdinalIgnoreCase))
            {
                continue;
            }
            var variable = new InterfaceVariable { Name = Name(parameter), Type = (string?)parameter.Attribute("DataType") ?? "" };
            ((string?)parameter.Attribute("Usage") == "Output" ? result.Outputs : result.Inputs).Add(variable);
        }
        result.Statics.AddRange(aoi.Elements("LocalTags").Elements("LocalTag")
            .Select(local => new InterfaceVariable { Name = Name(local), Type = (string?)local.Attribute("DataType") ?? "" }));
        return result;
    }

    private static TagInfo Tag(XElement tag, string scope) => new()
    {
        Name = Name(tag),
        Type = (string?)tag.Attribute("DataType") ?? "",
        Address = (string?)tag.Attribute("AliasFor") ?? "",
        Scope = scope,
    };

    private async Task<XElement> Collection(string xPath) =>
        Target(XDocument.Parse(await _engine.ExportAsync(xPath).ConfigureAwait(false)), xPath[(xPath.LastIndexOf('/') + 1)..]);

    // An export also carries context and dependencies; the collection asked for is the target.
    private static XElement Target(XDocument document, string name) =>
        document.Descendants(name).FirstOrDefault(element => (string?)element.Attribute("Use") == "Target")
            ?? document.Descendants(name).FirstOrDefault()
            ?? new XElement(name);

    private static string Name(XElement element) => (string?)element.Attribute("Name") ?? "";

    private static bool Same(string left, string right) => string.Equals(left, right, StringComparison.OrdinalIgnoreCase);
}
