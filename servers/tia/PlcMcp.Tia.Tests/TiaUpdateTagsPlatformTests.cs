using System;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Threading.Tasks;
using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using Xunit;
using Xunit.Abstractions;

namespace PlcMcp.Tia.Tests
{
    /// <summary>
    /// TESIS-TASK-C5-DOCUMENTAR-TAGS, platform: update_tags of mcp-tia with TIA Portal V20. Run by hand:
    /// <c>dotnet test servers/tia/PlcMcp.Tia.Tests -p:VSTestTestCaseFilter="FullyQualifiedName~TiaUpdateTagsPlatformTests"</c>.
    /// </summary>
    [Trait("Category", "Platform")]
    public class TiaUpdateTagsPlatformTests
    {
        private readonly ITestOutputHelper _output;
        private readonly string _work = Path.Combine(
            TiaPlatformFixture.RepoRoot(), "eval", "work", "platform", "tia-tags-" + DateTime.Now.ToString("yyyyMMdd-HHmmss"));

        public TiaUpdateTagsPlatformTests(ITestOutputHelper output)
        {
            _output = output;
            Directory.CreateDirectory(_work);
            if (string.IsNullOrEmpty(Environment.GetEnvironmentVariable(TiaProjectCreator.PasswordVariable)))
            {
                // A throwaway password for projects that only these tests use; it is never written.
                Environment.SetEnvironmentVariable(TiaProjectCreator.PasswordVariable, "Tp." + Guid.NewGuid().ToString("N").Substring(0, 8) + "Zq7");
            }
        }

        private async Task<TResult> CallAsync<TResult>(string tool, Func<JsonElement, Task<string>> call, object input, int show = 600)
        {
            using (var arguments = JsonDocument.Parse(ContractJson.Serialize(input)))
            {
                var json = await call(arguments.RootElement);
                _output.WriteLine($"{tool} -> {(json.Length > show ? json.Substring(0, show) + "…" : json)}");
                return ContractJson.Deserialize<TResult>(json);
            }
        }

        private Task<CompileProjectResult> CompileAsync(TiaTools tools, string project) => CallAsync<CompileProjectResult>(
            "compile_project", tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = project }, 1200);

        private string CallSource(TiaTools tools, string project)
        {
            var file = Path.Combine(_work, "main-" + Guid.NewGuid().ToString("N") + ".xml");
            tools.Blocks.ExportBlock(project, "Main", file);
            return XDocument.Load(file).Descendants("SW.Blocks.CompileUnit").Last().Element("AttributeList")!.ToString();
        }

        // A tag wired to a call is renamed and commented: the call follows it and the project compiles.
        [Fact]
        public async Task UpdateTags_TheCallFollowsARenamedTagAndTheProjectCompilesInTiaPortal()
        {
            using (var tools = TiaTools.CreateDefault(line => Console.Error.WriteLine(line)))
            {
                var create = ContractJson.Deserialize<CreateProjectInput>(File.ReadAllText(Path.Combine(
                    TiaPlatformFixture.RepoRoot(), "schemas", "fixtures", "create_project.input", "valid", "tia.json")));
                create.ProjectModel.ProjectName = "C5_Documentar_Tags";
                create.WorkDir = Path.Combine(_work, "proyecto");
                var project = (await CallAsync<CreateProjectResult>("create_project", tools.CreateProjectAsync, create)).ProjectPath!;
                var block = SimaticMlWriterTests.Fixture("temporizador");
                Assert.True((await CallAsync<ImportBlockResult>("import_block", tools.ImportBlockAsync,
                    new ImportBlockInput { Platform = Platforms.Tia, ProjectPath = project, Block = block })).Imported);
                Assert.True((await CompileAsync(tools, project)).Success);
                var call = new AddBlockCallInput { Platform = Platforms.Tia, ProjectPath = project, TargetBlock = "Main", BlockName = block.Name, InstanceName = block.Name + "_01" };
                call.Arguments.Add(new BlockArgument { Parameter = "Arranque", Operand = "DI_000" });
                call.Arguments.Add(new BlockArgument { Parameter = "Paro", Operand = "DI_001" });
                call.Arguments.Add(new BlockArgument { Parameter = "Motor", Operand = "DO_000" });
                Assert.True((await CallAsync<AddBlockCallResult>("add_block_call", tools.AddBlockCallAsync, call)).Added);
                Assert.True((await CompileAsync(tools, project)).Success);
                Assert.Contains("Name=\"DI_000\"", CallSource(tools, project));

                var input = new UpdateTagsInput { Platform = Platforms.Tia, ProjectPath = project };
                input.Tags.Add(new TagUpdate { Name = "DI_000", NewName = "Motor_Retardo_01_Arranque", Comment = "Arranque de Motor_Retardo_01" });
                input.Tags.Add(new TagUpdate { Name = "DO_000", Comment = "Motor de Motor_Retardo_01" });
                input.Tags.Add(new TagUpdate { Name = "DI_001", NewName = "DO_000" });
                var updated = await CallAsync<UpdateTagsResult>("update_tags", tools.UpdateTagsAsync, input, 1500);

                // The third tag asks for a name in use: it is an error and nothing else is lost.
                Assert.Single(updated.Errors);
                Assert.Equal(new[] { "DI_000", "DO_000" }, updated.Updated.Select(tag => tag.Name));
                Assert.True(updated.Updated[0].Renamed && updated.Updated[0].Commented);

                var compiled = await CompileAsync(tools, project);
                Assert.True(compiled.Success);
                var source = CallSource(tools, project);
                Assert.Contains("Name=\"Motor_Retardo_01_Arranque\"", source);
                Assert.DoesNotContain("Name=\"DI_000\"", source);
                var read = await CallAsync<ReadProjectResult>("read_project", tools.ReadProjectAsync,
                    new ReadProjectInput { Platform = Platforms.Tia, ProjectPath = project }, 200);
                Assert.Contains(read.Tags, tag => tag.Name == "Motor_Retardo_01_Arranque");
                Assert.DoesNotContain(read.Tags, tag => tag.Name == "DI_000");
                Assert.Contains(read.Tags, tag => tag.Name == "DI_001");
                _output.WriteLine("tag renamed and commented; the call of Main uses the new name; the project compiles with "
                    + compiled.Errors.Count + " errors");
            }
        }
    }
}
