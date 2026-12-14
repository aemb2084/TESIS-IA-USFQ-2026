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
    /// TESIS-TASK-C5-IMPORTAR-BLOQUE, platform: the tools of mcp-tia against TIA Portal V20. Run by hand:
    /// <c>dotnet test servers/tia/PlcMcp.Tia.Tests -p:VSTestTestCaseFilter="FullyQualifiedName~C5Tools"</c>.
    /// </summary>
    [Trait("Category", "Platform")]
    public class TiaC5ToolsPlatformTests : IClassFixture<TiaPlatformFixture>
    {
        private readonly TiaPlatformFixture _fixture;
        private readonly ITestOutputHelper _output;

        public TiaC5ToolsPlatformTests(TiaPlatformFixture fixture, ITestOutputHelper output)
        {
            _fixture = fixture;
            _output = output;
        }

        private async Task<TResult> CallAsync<TResult>(string tool, Func<JsonElement, Task<string>> call, object input)
        {
            using (var arguments = JsonDocument.Parse(ContractJson.Serialize(input)))
            {
                var json = await call(arguments.RootElement);
                _output.WriteLine($"{tool} -> {json}");
                return ContractJson.Deserialize<TResult>(json);
            }
        }

        private async Task<string> CreateProjectAsync(string name)
        {
            var input = ContractJson.Deserialize<CreateProjectInput>(File.ReadAllText(Path.Combine(
                TiaPlatformFixture.RepoRoot(), "schemas", "fixtures", "create_project.input", "valid", "tia.json")));
            input.ProjectModel.ProjectName = name;
            input.WorkDir = _fixture.Work;
            using (var arguments = JsonDocument.Parse(ContractJson.Serialize(input)))
            {
                var created = ContractJson.Deserialize<CreateProjectResult>(await _fixture.Tools.CreateProjectAsync(arguments.RootElement));
                Assert.Empty(created.Errors);
                return created.ProjectPath!;
            }
        }

        private string Export(string project, string block, string label)
        {
            var file = Path.Combine(_fixture.Work, $"c5-tools-{label}-{block}.xml");
            File.Delete(file);
            _fixture.Tools.Blocks.ExportBlock(project, block, file);
            return file;
        }

        // Scenarios 1, 3 and 4: imported, called, compiled; an existing block is kept; Main only grows.
        [Fact]
        public async Task C5Tools_Scenario1_3_4_ABlockIsImportedCalledAndCompiledInTiaPortal()
        {
            var project = await CreateProjectAsync("C5_Herramientas");
            var tools = _fixture.Tools;
            var block = SimaticMlWriterTests.Fixture("temporizador");
            var import = new ImportBlockInput { Platform = Platforms.Tia, ProjectPath = project, Block = block, Overwrite = false };

            var imported = await CallAsync<ImportBlockResult>("import_block", tools.ImportBlockAsync, import);
            Assert.Empty(imported.Errors);
            Assert.True(imported.Imported);

            // Scenario 3: the block exists now.
            var again = await CallAsync<ImportBlockResult>("import_block (again)", tools.ImportBlockAsync, import);
            Assert.False(again.Imported);
            Assert.Contains("ya existe", Assert.Single(again.Errors).Message);

            Assert.True((await CallAsync<CompileProjectResult>("compile_project", tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = project })).Success);
            var before = XDocument.Load(Export(project, "Main", "before"));

            var call = new AddBlockCallInput
            {
                Platform = Platforms.Tia,
                ProjectPath = project,
                TargetBlock = "Main",
                BlockName = block.Name,
                InstanceName = block.Name + "_01",
            };
            call.Arguments.Add(new BlockArgument { Parameter = "Arranque", Operand = "DI_000" });
            call.Arguments.Add(new BlockArgument { Parameter = "Paro", Operand = "DI_001" });
            call.Arguments.Add(new BlockArgument { Parameter = "Motor", Operand = "DO_000" });
            var added = await CallAsync<AddBlockCallResult>("add_block_call", tools.AddBlockCallAsync, call);
            Assert.Empty(added.Errors);
            Assert.True(added.Added);
            Assert.Equal(2, added.Network);
            Assert.Equal(new[] { "instance:" + block.Name + "_01" }, added.Created);

            var compiled = await CallAsync<CompileProjectResult>("compile_project", tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = project });
            Assert.True(compiled.Success);
            Assert.Empty(compiled.Errors);

            var listed = await CallAsync<ListBlocksResult>("list_blocks", tools.ListBlocksAsync, new ListBlocksInput { Platform = Platforms.Tia, ProjectPath = project });
            Assert.Contains(listed.Blocks, item => item.Name == "Main" && item.Kind == BlockKinds.Program);
            Assert.Contains(listed.Blocks, item => item.Name == block.Name && item.Kind == BlockKinds.FunctionBlock && item.Language == "LAD");
            Assert.Contains(listed.Blocks, item => item.Name == block.Name + "_01" && item.Kind == BlockKinds.DataBlock);

            // Scenario 4: the networks Main had are identical; one network was added at the end.
            var after = XDocument.Load(Export(project, "Main", "after"));
            var unitsBefore = before.Descendants("SW.Blocks.CompileUnit").Select(unit => unit.Element("AttributeList")!.ToString()).ToList();
            var unitsAfter = after.Descendants("SW.Blocks.CompileUnit").Select(unit => unit.Element("AttributeList")!.ToString()).ToList();
            Assert.Equal(unitsBefore.Count + 1, unitsAfter.Count);
            Assert.Equal(unitsBefore, unitsAfter.Take(unitsBefore.Count));
            Assert.Contains("Motor_Retardo", unitsAfter.Last());

            // Replacing a block that is already called, with the engineer's confirmation.
            import.Overwrite = true;
            var replaced = await CallAsync<ImportBlockResult>("import_block (overwrite)", tools.ImportBlockAsync, import);
            Assert.True(replaced.Imported);
            Assert.True((await CallAsync<CompileProjectResult>("compile_project", tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = project })).Success);
        }

        // Scenario 2: a block that passes the contract and fails to compile comes back with its location.
        [Fact]
        public async Task C5Tools_Scenario2_ARealCompilerErrorComesBackWithItsBlockAndNetwork()
        {
            var project = await CreateProjectAsync("C5_Error_Real");
            var block = SimaticMlWriterTests.Fixture("arranque_paro");
            // A contact on an INT: the contract accepts it (only the verifier of mcp-dominio would not).
            block.Interface.Inputs.Add(new LadderVariable { Name = "Velocidad", Type = LadderTypes.Int });
            block.Networks.Add(new LadderNetwork { Title = "Red con error" });
            block.Networks[1].Conditions.Add(new LadderCondition { Instruction = LadderInstructions.NormallyOpen, Operand = "Velocidad" });
            block.Networks[1].Outputs.Add(new LadderOutput { Instruction = LadderInstructions.Set, Operand = "Motor" });

            var imported = await CallAsync<ImportBlockResult>(
                "import_block", _fixture.Tools.ImportBlockAsync,
                new ImportBlockInput { Platform = Platforms.Tia, ProjectPath = project, Block = block, Overwrite = false });
            var compiled = await CallAsync<CompileProjectResult>(
                "compile_project", _fixture.Tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = project });

            Assert.True(imported.Imported, "TIA Portal imports the block; the compiler is the one that rejects it");
            Assert.False(compiled.Success);
            var error = compiled.Errors.First(candidate => candidate.Location.Block != null);
            Assert.Equal(block.Name, error.Location.Block);
            Assert.Equal(2, error.Location.Network);
            Assert.Equal(PlcErrorKind.Syntax, error.Kind);
            Assert.NotEmpty(error.OriginalMessage);
        }
    }
}
