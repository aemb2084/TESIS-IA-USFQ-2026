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
    /// TESIS-TASK-CONSOLA-CONVERSACION, platform: needs TIA Portal V20 with Openness. Two servers,
    /// each with its own TIA Portal: the second stands for the TIA Portal of the engineer. Run by
    /// hand:
    /// <c>dotnet test servers/tia/PlcMcp.Tia.Tests -p:VSTestTestCaseFilter="FullyQualifiedName~TiaCloseProjectPlatformTests"</c>.
    /// </summary>
    [Trait("Category", "Platform")]
    public class TiaCloseProjectPlatformTests
    {
        private readonly ITestOutputHelper _output;

        public TiaCloseProjectPlatformTests(ITestOutputHelper output) => _output = output;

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
        public async Task GivenAProjectTheServerHolds_WhenItIsClosed_ThenAnotherTiaPortalCanOpenIt()
        {
            var work = Path.Combine(
                TiaPlatformFixture.RepoRoot(), "eval", "work", "platform", "tia-cierre-" + DateTime.Now.ToString("yyyyMMdd-HHmmss"));
            Directory.CreateDirectory(work);
            var input = ContractJson.Deserialize<CreateProjectInput>(File.ReadAllText(Path.Combine(
                TiaPlatformFixture.RepoRoot(), "schemas", "fixtures", "create_project.input", "valid", "tia.json")));
            input.ProjectModel.ProjectName = "Cierre_01";
            input.WorkDir = work;
            var close = new CloseProjectInput { Platform = Platforms.Tia };

            using (var agent = TiaTools.CreateDefault(line => Console.Error.WriteLine(line)))
            using (var engineer = TiaTools.CreateDefault(line => Console.Error.WriteLine(line)))
            {
                // Before any project: nothing to close, and that is not an error.
                var nothing = await CallAsync<CloseProjectResult>("close_project (nothing open)", agent.CloseProjectAsync, close);
                Assert.False(nothing.Closed);
                Assert.Null(nothing.ProjectPath);
                Assert.Empty(nothing.Errors);

                var created = await CallAsync<CreateProjectResult>("create_project", agent.CreateProjectAsync, input);
                Assert.Empty(created.Errors);
                var project = created.ProjectPath!;
                var compiled = await CallAsync<CompileProjectResult>("compile_project", agent.CompileProjectAsync, new CompileProjectInput { ProjectPath = project });
                Assert.True(compiled.Success);
                var list = new ListBlocksInput { Platform = Platforms.Tia, ProjectPath = project };

                // What the engineer met: while the server holds the project, another TIA Portal
                // cannot open it.
                var locked = await CallAsync<ListBlocksResult>("list_blocks (second TIA Portal, project held)", engineer.ListBlocksAsync, list);
                Assert.NotEmpty(locked.Errors);
                Assert.Empty(locked.Blocks);

                var closed = await CallAsync<CloseProjectResult>("close_project", agent.CloseProjectAsync, close);
                Assert.True(closed.Closed);
                Assert.Equal(project, closed.ProjectPath);
                Assert.Empty(closed.Errors);

                var free = await CallAsync<ListBlocksResult>("list_blocks (second TIA Portal, project released)", engineer.ListBlocksAsync, list);
                Assert.Empty(free.Errors);
                Assert.Contains(free.Blocks, block => block.Name == "Main");

                // Closing twice closes nothing the second time.
                var again = await CallAsync<CloseProjectResult>("close_project (again)", agent.CloseProjectAsync, close);
                Assert.False(again.Closed);
                Assert.Empty(again.Errors);

                // The engineer closes; the server opens the project again in the same session,
                // and it is still compiled: closing saved it.
                var released = await CallAsync<CloseProjectResult>("close_project (second TIA Portal)", engineer.CloseProjectAsync, close);
                Assert.True(released.Closed);
                var reopened = await CallAsync<ListBlocksResult>("list_blocks (first server again)", agent.ListBlocksAsync, list);
                Assert.Empty(reopened.Errors);
                Assert.Contains(reopened.Blocks, block => block.Name == "Main");
                var recompiled = await CallAsync<CompileProjectResult>("compile_project (again)", agent.CompileProjectAsync, new CompileProjectInput { ProjectPath = project });
                Assert.True(recompiled.Success);
            }
        }
    }
}
