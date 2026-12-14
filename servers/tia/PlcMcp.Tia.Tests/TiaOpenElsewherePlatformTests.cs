using System;
using System.IO;
using System.Text.Json;
using System.Threading.Tasks;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using Xunit;
using Xunit.Abstractions;

namespace PlcMcp.Tia.Tests
{
    /// <summary>
    /// TESIS-TASK-MEMORIA-PROYECTO, story 5, platform: needs TIA Portal V20 with Openness. Two
    /// servers, each with its own TIA Portal: the first stands for the TIA Portal of the engineer,
    /// which has the project open; the second is the agent that tries to read it. Run by hand:
    /// <c>dotnet test servers/tia/PlcMcp.Tia.Tests -p:VSTestTestCaseFilter="FullyQualifiedName~TiaOpenElsewherePlatformTests"</c>.
    /// </summary>
    [Trait("Category", "Platform")]
    public class TiaOpenElsewherePlatformTests
    {
        private readonly ITestOutputHelper _output;

        public TiaOpenElsewherePlatformTests(ITestOutputHelper output) => _output = output;

        private async Task<T> CallAsync<T>(string label, Func<JsonElement, Task<string>> tool, object input)
        {
            using (var arguments = JsonDocument.Parse(ContractJson.Serialize(input)))
            {
                var json = await tool(arguments.RootElement);
                _output.WriteLine(label + " -> " + json);
                return ContractJson.Deserialize<T>(json);
            }
        }

        [Fact]
        public async Task Scenario1_GivenAProjectOpenInAnotherTiaPortal_WhenTheAgentReadsIt_ThenTheErrorSaysSo()
        {
            var work = Path.Combine(
                TiaPlatformFixture.RepoRoot(), "eval", "work", "platform", "tia-abierto-" + DateTime.Now.ToString("yyyyMMdd-HHmmss"));
            Directory.CreateDirectory(work);
            var input = ContractJson.Deserialize<CreateProjectInput>(File.ReadAllText(Path.Combine(
                TiaPlatformFixture.RepoRoot(), "schemas", "fixtures", "create_project.input", "valid", "tia.json")));
            input.ProjectModel.ProjectName = "Abierto_01";
            input.WorkDir = work;

            using (var engineer = TiaTools.CreateDefault(line => Console.Error.WriteLine(line)))
            using (var agent = TiaTools.CreateDefault(line => Console.Error.WriteLine(line)))
            {
                var created = await CallAsync<CreateProjectResult>("create_project (engineer)", engineer.CreateProjectAsync, input);
                Assert.Empty(created.Errors);
                var project = created.ProjectPath!;

                var read = await CallAsync<ReadProjectResult>(
                    "read_project (agent, project open elsewhere)",
                    agent.ReadProjectAsync,
                    new ReadProjectInput { Platform = Platforms.Tia, ProjectPath = project });
                var error = Assert.Single(read.Errors);
                Assert.Equal(Messages.ProjectOpenElsewhere(Platforms.Tia), error.Message);
                Assert.Contains("already been opened", error.OriginalMessage);

                var listed = await CallAsync<ListBlocksResult>(
                    "list_blocks (agent, project open elsewhere)",
                    agent.ListBlocksAsync,
                    new ListBlocksInput { Platform = Platforms.Tia, ProjectPath = project });
                Assert.Equal(Messages.ProjectOpenElsewhere(Platforms.Tia), Assert.Single(listed.Errors).Message);

                // The agent closed nothing: the project is still open in the other instance, and
                // once the engineer closes it the same request works.
                var closed = await CallAsync<CloseProjectResult>("close_project (engineer)", engineer.CloseProjectAsync, new CloseProjectInput { Platform = Platforms.Tia });
                Assert.True(closed.Closed);
                var again = await CallAsync<ReadProjectResult>(
                    "read_project (agent, project released)",
                    agent.ReadProjectAsync,
                    new ReadProjectInput { Platform = Platforms.Tia, ProjectPath = project });
                Assert.Empty(again.Errors);
            }
        }
    }
}
