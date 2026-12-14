using System;
using System.Collections.Generic;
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
    /// TESIS-TASK-C4-FACTIBILIDAD, platform: what changes in a TIA Portal V20 project when a block
    /// that is already called is replaced, and when one network of a block is replaced. Run by hand:
    /// <c>dotnet test servers/tia/PlcMcp.Tia.Tests -p:VSTestTestCaseFilter="FullyQualifiedName~C4Feasibility"</c>.
    /// </summary>
    [Trait("Category", "Platform")]
    public class TiaC4FeasibilityTests : IClassFixture<TiaPlatformFixture>
    {
        private const string Instance = "Motor_Retardo_01";

        private readonly TiaPlatformFixture _fixture;
        private readonly ITestOutputHelper _output;

        public TiaC4FeasibilityTests(TiaPlatformFixture fixture, ITestOutputHelper output)
        {
            _fixture = fixture;
            _output = output;
        }

        private TiaTools Tools => _fixture.Tools;

        private async Task<TResult> CallAsync<TResult>(string tool, Func<JsonElement, Task<string>> call, object input, int show = 500)
        {
            using (var arguments = JsonDocument.Parse(ContractJson.Serialize(input)))
            {
                var json = await call(arguments.RootElement);
                _output.WriteLine($"{tool} -> {(json.Length > show ? json.Substring(0, show) + "…" : json)}");
                return ContractJson.Deserialize<TResult>(json);
            }
        }

        private async Task<string> CreateProjectAsync(string name)
        {
            var input = ContractJson.Deserialize<CreateProjectInput>(File.ReadAllText(Path.Combine(
                TiaPlatformFixture.RepoRoot(), "schemas", "fixtures", "create_project.input", "valid", "tia.json")));
            input.ProjectModel.ProjectName = name;
            input.WorkDir = _fixture.Work;
            return (await CallAsync<CreateProjectResult>("create_project", Tools.CreateProjectAsync, input)).ProjectPath!;
        }

        private Task<CompileProjectResult> CompileAsync(string project) => CallAsync<CompileProjectResult>(
            "compile_project", Tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = project }, 1500);

        private Task<ImportBlockResult> ImportAsync(string project, LadderBlock block, bool overwrite) => CallAsync<ImportBlockResult>(
            "import_block", Tools.ImportBlockAsync,
            new ImportBlockInput { Platform = Platforms.Tia, ProjectPath = project, Block = block, Overwrite = overwrite });

        private Task<ExportBlockResult> ExportAsync(string project, string block) => CallAsync<ExportBlockResult>(
            "export_block", Tools.ExportBlockAsync,
            new ExportBlockInput { Platform = Platforms.Tia, ProjectPath = project, BlockName = block }, 200);

        private async Task CallFromMainAsync(string project, LadderBlock block)
        {
            var call = new AddBlockCallInput
            {
                Platform = Platforms.Tia,
                ProjectPath = project,
                TargetBlock = "Main",
                BlockName = block.Name,
                InstanceName = Instance,
            };
            call.Arguments.Add(new BlockArgument { Parameter = "Arranque", Operand = "DI_000" });
            call.Arguments.Add(new BlockArgument { Parameter = "Paro", Operand = "DI_001" });
            call.Arguments.Add(new BlockArgument { Parameter = "Motor", Operand = "DO_000" });
            Assert.True((await CallAsync<AddBlockCallResult>("add_block_call", Tools.AddBlockCallAsync, call)).Added);
        }

        private XDocument Raw(string project, string block)
        {
            var file = Path.Combine(_fixture.Work, "c4-" + Guid.NewGuid().ToString("N") + ".xml");
            Tools.Blocks.ExportBlock(project, block, file);
            return XDocument.Load(file);
        }

        private void ImportRaw(string project, XDocument document)
        {
            var file = Path.Combine(_fixture.Work, "c4-" + Guid.NewGuid().ToString("N") + ".xml");
            document.Save(file);
            Tools.Blocks.ImportBlock(project, file);
            Tools.Blocks.Save(project);
        }

        /// <summary>The source of every network of an exported block, as TIA Portal wrote it.</summary>
        private static List<string> Sources(XDocument block) => block.Descendants("SW.Blocks.CompileUnit")
            .Select(unit => unit.Element("AttributeList")!.ToString()).ToList();

        /// <summary>The members of an exported instance DB, with their type.</summary>
        private static List<string> Members(XDocument db) => db.Descendants()
            .Where(element => element.Name.LocalName == "Member")
            .Select(member => $"{(string)member.Attribute("Name")}:{(string)member.Attribute("Datatype")}").ToList();

        private static LadderBlock Timer() => SimaticMlWriterTests.Fixture("temporizador");

        /// <summary>The four edits of the backlog over the block of three networks.</summary>
        private static IEnumerable<(string Label, bool ChangesInternals, LadderBlock Block)> Edits()
        {
            var preset = Timer();
            preset.Networks[1].Outputs[0].PresetMs = 8000;
            yield return ("a) otro preajuste", false, preset);

            var network = Timer();
            network.Networks[2].Conditions.Add(new LadderCondition { Instruction = LadderInstructions.NormallyClosed, Operand = "Paro" });
            yield return ("b) otra red", false, network);

            var variable = Timer();
            variable.Interface.Statics.Add(new LadderVariable { Name = "Listo", Type = LadderTypes.Bool });
            variable.Networks[2].Outputs.Add(new LadderOutput { Instruction = LadderInstructions.Coil, Operand = "Listo" });
            yield return ("c) una variable interna más", true, variable);

            var timer = Timer();
            timer.Interface.Statics.Add(new LadderVariable { Name = "Retardo_Paro", Type = LadderTypes.Timer });
            timer.Interface.Statics.Add(new LadderVariable { Name = "Aviso", Type = LadderTypes.Bool });
            var extra = new LadderNetwork { Title = "Segundo retardo" };
            extra.Conditions.Add(new LadderCondition { Instruction = LadderInstructions.NormallyOpen, Operand = "Enclavado" });
            extra.Outputs.Add(new LadderOutput { Instruction = LadderInstructions.Ton, Instance = "Retardo_Paro", PresetMs = 3000 });
            timer.Networks.Add(extra);
            var last = new LadderNetwork { Title = "Aviso" };
            last.Conditions.Add(new LadderCondition { Instruction = LadderInstructions.NormallyOpen, Operand = "Retardo_Paro.Q" });
            last.Outputs.Add(new LadderOutput { Instruction = LadderInstructions.Coil, Operand = "Aviso" });
            timer.Networks.Add(last);
            yield return ("d) un temporizador más", true, timer);
        }

        // Scenarios 1 and 2: a block that is already called is replaced; the call and the instance.
        [Fact]
        public async Task C4Feasibility_Scenario1_2_ReplacingACalledBlockKeepsTheCallAndTheInstance()
        {
            var project = await CreateProjectAsync("C4_Factibilidad_Bloque");
            var block = Timer();
            Assert.True((await ImportAsync(project, block, false)).Imported);
            Assert.True((await CompileAsync(project)).Success);
            await CallFromMainAsync(project, block);
            Assert.True((await CompileAsync(project)).Success);
            var call = Sources(Raw(project, "Main"));
            var members = Members(Raw(project, Instance));
            _output.WriteLine($"instance DB before: {string.Join(", ", members)}");

            foreach (var edit in Edits())
            {
                _output.WriteLine("=== " + edit.Label);
                var imported = await ImportAsync(project, edit.Block, true);
                var listed = Tools.Blocks.ListBlocks(project);
                _output.WriteLine("after the import, consistent: " + string.Join(", ", listed.Select(item => $"{item.Name}={item.Consistent}")));
                var compiled = await CompileAsync(project);
                listed = Tools.Blocks.ListBlocks(project);
                _output.WriteLine("after compiling, consistent: " + string.Join(", ", listed.Select(item => $"{item.Name}={item.Consistent}")));
                _output.WriteLine($"{edit.Label}: imported {imported.Imported}, compiles {compiled.Success}, errors {compiled.Errors.Count}");

                Assert.True(imported.Imported, edit.Label);
                Assert.True(compiled.Success, edit.Label);
                var membersAfter = Members(Raw(project, Instance));
                _output.WriteLine($"instance DB after: {string.Join(", ", membersAfter)}");
                Assert.Equal(call, Sources(Raw(project, "Main")));
                Assert.Contains(listed, item => item.Name == Instance && item.Consistent);
                if (!edit.ChangesInternals)
                {
                    Assert.Equal(members, membersAfter);
                }
                var read = await ExportAsync(project, block.Name);
                Assert.Equal(edit.Block.Networks.Count, read.Networks.Count);
            }
        }

        // Scenarios 3 and 4: one network of a block is replaced; the others are identical.
        [Fact]
        public async Task C4Feasibility_Scenario3_4_ReplacingOneNetworkLeavesTheOthersIdentical()
        {
            var project = await CreateProjectAsync("C4_Factibilidad_Red");
            var block = Timer();
            Assert.True((await ImportAsync(project, block, false)).Imported);
            Assert.True((await CompileAsync(project)).Success);
            await CallFromMainAsync(project, block);
            Assert.True((await CompileAsync(project)).Success);

            // Scenario 3: the second network of the function block.
            var before = await ExportAsync(project, block.Name);
            var rawBefore = Raw(project, block.Name);
            var sourcesBefore = Sources(rawBefore);
            var edited = Timer();
            edited.Networks[1].Outputs[0].PresetMs = 8000;
            edited.Networks[1].Conditions.Add(new LadderCondition { Instruction = LadderInstructions.NormallyClosed, Operand = "Paro" });
            var written = new SimaticMlWriter().Write(edited);
            Assert.Empty(written.Errors);
            SimaticMlNetworks.Replace(rawBefore, 2, SimaticMlNetworks.Unit(XDocument.Parse(written.Text!), 2));
            ImportRaw(project, rawBefore);
            Assert.True((await CompileAsync(project)).Success);

            var after = await ExportAsync(project, block.Name);
            var sourcesAfter = Sources(Raw(project, block.Name));
            _output.WriteLine($"FB: source of network 1 identical {sourcesBefore[0] == sourcesAfter[0]}, network 3 identical {sourcesBefore[2] == sourcesAfter[2]}");
            Assert.Equal(3, after.Networks.Count);
            Assert.Equal(ContractJson.Serialize(before.Networks[0]), ContractJson.Serialize(after.Networks[0]));
            Assert.Equal(ContractJson.Serialize(before.Networks[2]), ContractJson.Serialize(after.Networks[2]));
            Assert.Equal(ContractJson.Serialize(edited.Networks[1]), ContractJson.Serialize(after.Networks[1].Network));
            Assert.Equal(sourcesBefore[0], sourcesAfter[0]);
            Assert.Equal(sourcesBefore[2], sourcesAfter[2]);

            // Scenario 4: Main has an empty network and the call. The first becomes logic over
            // global tags, and then that logic is replaced; the call must stay as it was.
            var call = Sources(Raw(project, "Main"))[1];
            foreach (var negated in new[] { false, true })
            {
                var main = Raw(project, "Main");
                SimaticMlNetworks.Replace(main, 1, SimaticMlNetworks.Global(MainLogic(negated)));
                ImportRaw(project, main);
                Assert.True((await CompileAsync(project)).Success);
                var sources = Sources(Raw(project, "Main"));
                _output.WriteLine($"Main, logic replaced (negated {negated}): {sources.Count} networks, call identical {sources[1] == call}");
                Assert.Equal(2, sources.Count);
                Assert.Equal(call, sources[1]);
            }
            var read = await ExportAsync(project, "Main");
            Assert.Equal(NetworkStatus.Converted, read.Networks[0].Status);
            Assert.Equal(NetworkStatus.Unsupported, read.Networks[1].Status);
        }

        /// <summary>A network over the tags of the fixture project, written as for a function block.</summary>
        private static XElement MainLogic(bool negated)
        {
            var block = new LadderBlock { Name = "Auxiliar", Description = "" };
            block.Interface.Inputs.Add(new LadderVariable { Name = "DI_001", Type = LadderTypes.Bool });
            block.Interface.Outputs.Add(new LadderVariable { Name = "DO_000", Type = LadderTypes.Bool });
            var network = new LadderNetwork { Title = "Lógica propia" };
            network.Conditions.Add(new LadderCondition
            {
                Instruction = negated ? LadderInstructions.NormallyClosed : LadderInstructions.NormallyOpen,
                Operand = "DI_001",
            });
            network.Outputs.Add(new LadderOutput { Instruction = LadderInstructions.Coil, Operand = "DO_000" });
            block.Networks.Add(network);
            var written = new SimaticMlWriter().Write(block);
            Assert.Empty(written.Errors);
            return SimaticMlNetworks.Unit(XDocument.Parse(written.Text!), 1);
        }
    }
}
