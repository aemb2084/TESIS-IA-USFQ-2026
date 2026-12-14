using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Session;

namespace PlcMcp.Logix.Tests;

/// <summary>
/// TESIS-TASK-C5-DOCUMENTAR-TAGS: update_tags of mcp-logix against a simulated engine. The SDK
/// has no operation to rename a tag: the description is written by a partial import and a new
/// name comes back as a manual instruction, never omitted.
/// </summary>
public sealed class LogixTagUpdaterTests : IDisposable
{
    private const string TagsPath = "Controller/Tags";

    private readonly string _project = Path.Combine(Path.GetTempPath(), "plcmcp-" + Guid.NewGuid().ToString("N") + ".ACD");
    private readonly List<string> _log = [];
    private readonly FakeEngine _engine = new();

    public LogixTagUpdaterTests()
    {
        File.WriteAllText(_project, "x");
        _engine.Exports[TagsPath] = new XElement("RSLogix5000Content", new XElement("Controller", new XElement("Tags", new XAttribute("Use", "Target"),
            Tag("DI_000", "Local:1:I.Data.0", null),
            Tag("DI_001", "Local:1:I.Data.1", "Texto anterior"),
            Tag("DO_000", "Local:2:O.Data.0", null)))).ToString();
    }

    public void Dispose() => File.Delete(_project);

    private static XElement Tag(string name, string alias, string? description)
    {
        var tag = new XElement("Tag", new XAttribute("Name", name), new XAttribute("TagType", "Alias"), new XAttribute("AliasFor", alias));
        if (description != null)
        {
            tag.Add(new XElement("Description", new XCData(description)));
        }
        return tag;
    }

    private sealed class FakeEngine : ILogixBlockEngine
    {
        public Dictionary<string, string> Exports { get; } = [];

        public List<string> Calls { get; } = [];

        public List<(string Path, string File)> Imports { get; } = [];

        public string? ImportFailure { get; set; }

        public Task EnsureOpenAsync(string acdPath)
        {
            Calls.Add("open");
            return Task.CompletedTask;
        }

        public Task SaveAsync()
        {
            Calls.Add("save");
            return Task.CompletedTask;
        }

        public Task<string> ExportAsync(string xPath) => Task.FromResult(Exports[xPath]);

        public Task<LogixImportResult> ImportAsync(string xPath, string l5x)
        {
            Calls.Add("import");
            Imports.Add((xPath, l5x));
            return Task.FromResult(ImportFailure == null ? LogixImportResult.Success : LogixImportResult.Failed(ImportFailure));
        }

        public Task<LogixImportResult> ImportRungsAsync(string routineXPath, uint position, uint replace, string l5x) =>
            throw new InvalidOperationException("update_tags never imports rungs.");
    }

    private LogixTagUpdater Updater(bool connects = true) => new(
        _engine,
        async open =>
        {
            if (connects)
            {
                await open();
            }
            return new SessionOpenResult(connects, 1, connects ? "" : "No se pudo abrir la sesión con Studio 5000.", connects ? "" : "timeout");
        },
        _log.Add);

    private UpdateTagsInput Input(params TagUpdate[] tags)
    {
        var input = new UpdateTagsInput { Platform = Platforms.Logix, ProjectPath = _project };
        input.Tags.AddRange(tags);
        return input;
    }

    private XElement Imported(int index = 0) =>
        XDocument.Parse(_engine.Imports[index].File).Descendants("Tag").Single();

    [Fact]
    public async Task GivenAComment_WhenUpdated_ThenTheTagIsImportedWithItsDescriptionAndTheProjectSaved()
    {
        var result = await Updater().UpdateAsync(Input(new TagUpdate { Name = "di_000", Comment = "Marcha de la bomba de ácido" }));

        Assert.Empty(result.Errors);
        Assert.Empty(result.NotUpdated);
        var updated = Assert.Single(result.Updated);
        Assert.Equal(("di_000", "DI_000", false, true), (updated.Name, updated.NewName, updated.Renamed, updated.Commented));
        Assert.Equal(TagsPath, _engine.Imports.Single().Path);
        var tag = Imported();
        // The tag is the one of the project with its description: nothing else changes.
        Assert.Equal("DI_000", (string?)tag.Attribute("Name"));
        Assert.Equal("Local:1:I.Data.0", (string?)tag.Attribute("AliasFor"));
        Assert.Equal("Marcha de la bomba de ácido", tag.Element("Description")!.Value);
        Assert.Same(tag.Element("Description"), tag.Elements().First());
        Assert.Equal(new[] { "open", "import", "save" }, _engine.Calls);
    }

    [Fact]
    public async Task GivenATagWithADescription_WhenUpdated_ThenItIsReplacedOrRemoved()
    {
        await Updater().UpdateAsync(Input(new TagUpdate { Name = "DI_001", Comment = "Paro" }));
        Assert.Equal("Paro", Imported().Elements("Description").Single().Value);

        await Updater().UpdateAsync(Input(new TagUpdate { Name = "DI_001", Comment = "" }));
        Assert.Empty(Imported(1).Elements("Description"));
    }

    [Fact]
    public async Task GivenANewName_WhenUpdated_ThenItComesBackAsAManualInstruction()
    {
        var result = await Updater().UpdateAsync(Input(
            new TagUpdate { Name = "DI_000", NewName = "Bomba_Acido_Marcha", Comment = "Marcha" },
            new TagUpdate { Name = "DO_000", NewName = "Bomba_Acido_Linea" }));

        Assert.Empty(result.Errors);
        // The comment was written; the name is left to the engineer, with what to do.
        var updated = Assert.Single(result.Updated);
        Assert.Equal(("DI_000", "DI_000", false, true), (updated.Name, updated.NewName, updated.Renamed, updated.Commented));
        Assert.Equal(new[] { "DI_000", "DO_000" }, result.NotUpdated.Select(tag => tag.Name));
        Assert.Contains("Bomba_Acido_Marcha", result.NotUpdated[0].ManualInstruction);
        Assert.Contains("Controller Tags", result.NotUpdated[0].ManualInstruction);
        Assert.Single(_engine.Imports);
    }

    [Fact]
    public async Task GivenOnlyNewNames_WhenUpdated_ThenTheProjectIsNotTouched()
    {
        var result = await Updater().UpdateAsync(Input(new TagUpdate { Name = "DI_000", NewName = "Marcha" }));

        Assert.Single(result.NotUpdated);
        Assert.DoesNotContain("import", _engine.Calls);
        Assert.DoesNotContain("save", _engine.Calls);
    }

    [Fact]
    public async Task GivenATagThatIsNotInTheProject_WhenUpdated_ThenItIsAnErrorAndTheOthersAreAttended()
    {
        var result = await Updater().UpdateAsync(Input(
            new TagUpdate { Name = "DI_099", Comment = "x" },
            new TagUpdate { Name = "DO_000", Comment = "Contactor" }));

        Assert.Contains("DI_099", Assert.Single(result.Errors).Message);
        Assert.Equal("DO_000", Assert.Single(result.Updated).Name);
    }

    [Fact]
    public async Task GivenStudio5000RejectsTheImport_WhenUpdated_ThenTheErrorKeepsTheOriginalMessage()
    {
        _engine.ImportFailure = "RxE_IMPORT_FAILED";

        var result = await Updater().UpdateAsync(Input(new TagUpdate { Name = "DI_000", Comment = "Marcha" }));

        var error = Assert.Single(result.Errors);
        Assert.Contains("DI_000", error.Message);
        Assert.Equal("RxE_IMPORT_FAILED", error.OriginalMessage);
        Assert.Empty(result.Updated);
        Assert.DoesNotContain("save", _engine.Calls);
    }

    [Fact]
    public async Task GivenAnotherPlatformOrNoSession_WhenUpdated_ThenNothingIsTouched()
    {
        var other = Input(new TagUpdate { Name = "DI_000", Comment = "x" });
        other.Platform = Platforms.Tia;
        Assert.Single((await Updater().UpdateAsync(other)).Errors);

        var closed = await Updater(connects: false).UpdateAsync(Input(new TagUpdate { Name = "DI_000", Comment = "x" }));
        Assert.Single(closed.Errors);
        Assert.Empty(_engine.Calls);
    }

    [Fact]
    public void TheToolIsDescribedAndItsInputIsTheOneOfTheContract()
    {
        Assert.Contains("update_tags", LogixTagUpdater.Description);
        Assert.Contains("\"new_name\"", ContractSchemas.ToolInput("update_tags").GetRawText());
    }
}
