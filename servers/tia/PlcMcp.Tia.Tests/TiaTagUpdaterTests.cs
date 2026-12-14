using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Session;
using Xunit;

namespace PlcMcp.Tia.Tests
{
    /// <summary>
    /// TESIS-TASK-C5-DOCUMENTAR-TAGS: update_tags of mcp-tia against a simulated engine. A tag gets
    /// a new name, a comment or both; what cannot be done comes back as an error of that tag and
    /// the other tags are still attended.
    /// </summary>
    public class TiaTagUpdaterTests : IDisposable
    {
        private readonly string _project = Path.Combine(Path.GetTempPath(), "plcmcp-" + Guid.NewGuid().ToString("N") + ".ap20");
        private readonly List<string> _log = new List<string>();
        private readonly FakeEngine _engine = new FakeEngine();

        public TiaTagUpdaterTests() => File.WriteAllText(_project, "x");

        public void Dispose() => File.Delete(_project);

        private sealed class FakeEngine : ITiaTagEngine
        {
            public List<string> Names { get; } = new List<string> { "DI_000", "DI_001", "DO_000" };

            public Dictionary<string, string> Comments { get; } = new Dictionary<string, string>();

            public List<string> Calls { get; } = new List<string>();

            public string? RenameFailure { get; set; }

            public IReadOnlyList<string> TagNames(string projectPath) => Names.ToList();

            public void RenameTag(string projectPath, string name, string newName)
            {
                Calls.Add($"rename:{name}>{newName}");
                if (RenameFailure != null)
                {
                    throw new InvalidOperationException(RenameFailure);
                }
                Names[Names.IndexOf(name)] = newName;
            }

            public void SetTagComment(string projectPath, string name, string comment)
            {
                Calls.Add($"comment:{name}={comment}");
                Comments[name] = comment;
            }

            public void Save(string projectPath) => Calls.Add("save");
        }

        private TiaTagUpdater Updater(bool connects = true) => new TiaTagUpdater(
            _engine,
            () => Task.FromResult(new SessionOpenResult(connects, 1, connects ? "" : "No se pudo abrir la sesión con TIA Portal.", connects ? "" : "timeout")),
            _log.Add);

        private UpdateTagsInput Input(params TagUpdate[] tags)
        {
            var input = new UpdateTagsInput { Platform = Platforms.Tia, ProjectPath = _project };
            input.Tags.AddRange(tags);
            return input;
        }

        [Fact]
        public async Task GivenANameAndAComment_WhenUpdated_ThenTheTagIsRenamedCommentedAndTheProjectSaved()
        {
            var result = await Updater().UpdateAsync(Input(
                new TagUpdate { Name = "DI_000", NewName = "Bomba_Acido_Marcha", Comment = "Marcha de la bomba de ácido" },
                new TagUpdate { Name = "DO_000", Comment = "Contactor de línea" },
                new TagUpdate { Name = "DI_001", NewName = "Bomba_Acido_Paro" }));

            Assert.Empty(result.Errors);
            Assert.Empty(result.NotUpdated);
            Assert.Equal(
                new[] { "DI_000>Bomba_Acido_Marcha:True:True", "DO_000>DO_000:False:True", "DI_001>Bomba_Acido_Paro:True:False" },
                result.Updated.Select(tag => $"{tag.Name}>{tag.NewName}:{tag.Renamed}:{tag.Commented}"));
            Assert.Equal(new[] { "Bomba_Acido_Marcha", "Bomba_Acido_Paro", "DO_000" }, _engine.Names);
            // The comment is written before the name changes, on the name the project has.
            Assert.Equal(
                new[]
                {
                    "comment:DI_000=Marcha de la bomba de ácido", "rename:DI_000>Bomba_Acido_Marcha",
                    "comment:DO_000=Contactor de línea", "rename:DI_001>Bomba_Acido_Paro", "save",
                },
                _engine.Calls);
            AssertContract(result);
        }

        [Fact]
        public async Task GivenATagWrittenInAnotherCase_WhenUpdated_ThenTheNameOfTheProjectIsUsed()
        {
            var result = await Updater().UpdateAsync(Input(new TagUpdate { Name = "di_000", Comment = "Marcha" }));

            Assert.Empty(result.Errors);
            Assert.Equal("Marcha", _engine.Comments["DI_000"]);
        }

        [Fact]
        public async Task GivenATagThatIsNotInTheProject_WhenUpdated_ThenItIsAnErrorAndTheOthersAreAttended()
        {
            var result = await Updater().UpdateAsync(Input(
                new TagUpdate { Name = "DI_099", NewName = "No_Existe" },
                new TagUpdate { Name = "DI_001", Comment = "Paro" }));

            var error = Assert.Single(result.Errors);
            Assert.Contains("DI_099", error.Message);
            Assert.Equal("DI_001", Assert.Single(result.Updated).Name);
            Assert.Contains("save", _engine.Calls);
            AssertContract(result);
        }

        [Theory]
        [InlineData("do_000")]
        [InlineData("1Bomba")]
        [InlineData("Nombre con espacios")]
        public async Task GivenANameInUseOrNotValid_WhenUpdated_ThenTheTagKeepsItsName(string newName)
        {
            var result = await Updater().UpdateAsync(Input(new TagUpdate { Name = "DI_000", NewName = newName }));

            Assert.Contains(newName, Assert.Single(result.Errors).Message);
            Assert.Empty(result.Updated);
            Assert.Empty(_engine.Calls);
            Assert.Contains("DI_000", _engine.Names);
        }

        [Fact]
        public async Task GivenTheSameNameItHas_WhenUpdated_ThenNothingIsRenamed()
        {
            var result = await Updater().UpdateAsync(Input(new TagUpdate { Name = "DI_000", NewName = "DI_000", Comment = "Marcha" }));

            Assert.Empty(result.Errors);
            var updated = Assert.Single(result.Updated);
            Assert.False(updated.Renamed);
            Assert.True(updated.Commented);
            Assert.DoesNotContain(_engine.Calls, call => call.StartsWith("rename", StringComparison.Ordinal));
        }

        [Fact]
        public async Task GivenTiaPortalRejectsTheRename_WhenUpdated_ThenTheErrorKeepsTheOriginalMessage()
        {
            _engine.RenameFailure = "The name is already used by a block.";

            var result = await Updater().UpdateAsync(Input(new TagUpdate { Name = "DI_000", NewName = "Motor" }));

            var error = Assert.Single(result.Errors);
            Assert.Contains("DI_000", error.Message);
            Assert.Contains("already used by a block", error.OriginalMessage);
            Assert.Empty(result.Updated);
            Assert.DoesNotContain("save", _engine.Calls);
        }

        [Fact]
        public async Task GivenAnotherPlatformOrNoSession_WhenUpdated_ThenNothingIsTouched()
        {
            var other = Input(new TagUpdate { Name = "DI_000", Comment = "x" });
            other.Platform = Platforms.Logix;
            Assert.Single((await Updater().UpdateAsync(other)).Errors);

            var closed = await Updater(connects: false).UpdateAsync(Input(new TagUpdate { Name = "DI_000", Comment = "x" }));
            Assert.Single(closed.Errors);
            Assert.Empty(_engine.Calls);
        }

        [Fact]
        public void TheToolIsDescribedAndItsInputIsTheOneOfTheContract()
        {
            Assert.Contains("update_tags", TiaTagUpdater.Description);
            Assert.Contains("\"new_name\"", ContractSchemas.ToolInput("update_tags").GetRawText());
        }

        private static void AssertContract(UpdateTagsResult result)
        {
            var json = ContractJson.Serialize(result);
            Assert.Contains("\"not_updated\"", json);
            Assert.Contains("\"updated\"", json);
        }
    }
}
