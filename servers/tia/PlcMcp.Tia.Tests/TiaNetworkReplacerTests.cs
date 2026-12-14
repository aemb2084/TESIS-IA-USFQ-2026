using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Session;
using Xunit;

namespace PlcMcp.Tia.Tests
{
    /// <summary>
    /// TESIS-TASK-C4-REEMPLAZAR-RED: replace_network of mcp-tia against a simulated engine. The
    /// function block is the one the writer of the product produces; the OB is the export of an
    /// own project kept in <c>Feasibility/handmade</c>.
    /// </summary>
    public class TiaNetworkReplacerTests : IDisposable
    {
        private static readonly XNamespace Flg = "http://www.siemens.com/automation/Openness/SW/NetworkSource/FlgNet/v5";

        private readonly string _project = Path.Combine(Path.GetTempPath(), "plcmcp-" + Guid.NewGuid().ToString("N") + ".ap20");
        private readonly List<string> _log = new List<string>();
        private readonly FakeEngine _engine = new FakeEngine();

        public TiaNetworkReplacerTests()
        {
            File.WriteAllText(_project, "x");
            _engine.Add("Motor_Retardo", "FB", "LAD", new SimaticMlWriter().Write(SimaticMlWriterTests.Fixture("temporizador")).Text);
            _engine.Add("Main", "OB", "LAD", File.ReadAllText(Path.Combine(
                TiaPlatformFixture.RepoRoot(), "servers", "tia", "PlcMcp.Tia.Tests", "Feasibility", "handmade", "Main.xml")));
            _engine.Add("Motor_Retardo_01", "InstanceDB", "DB", null);
        }

        public void Dispose() => File.Delete(_project);

        private sealed class FakeEngine : ITiaBlockEngine
        {
            public List<TiaBlockInfo> Listed { get; } = new List<TiaBlockInfo>();

            public Dictionary<string, string> Xml { get; } = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);

            public List<string> Calls { get; } = new List<string>();

            public List<string> Files { get; } = new List<string>();

            public string? ImportFailure { get; set; }

            public IReadOnlyList<TiaBlockInfo> ListBlocks(string projectPath) => Listed;

            public void ExportBlock(string projectPath, string blockName, string xmlFile)
            {
                Calls.Add("export:" + blockName);
                Files.Add(xmlFile);
                File.WriteAllText(xmlFile, Xml[blockName]);
            }

            public void ImportBlock(string projectPath, string xmlFile)
            {
                Calls.Add("import");
                Files.Add(xmlFile);
                if (ImportFailure != null)
                {
                    throw new InvalidOperationException(ImportFailure);
                }
                var document = XDocument.Load(xmlFile);
                var name = document.Descendants("Name").First().Value;
                Xml[name] = document.ToString();
            }

            public void CreateInstanceDb(string projectPath, string functionBlock, string dbName) => Calls.Add("instance");

            public string ControllerName(string projectPath) => "6ES7 511-1AK02-0AB0";

            public void Save(string projectPath) => Calls.Add("save");

            public IReadOnlyList<string> CompileTree(string projectPath) => new List<string>();

            public void Add(string name, string kind, string language, string? xml, bool consistent = true)
            {
                Listed.Add(new TiaBlockInfo(name, kind, language, Listed.Count + 1, consistent));
                if (xml != null)
                {
                    Xml[name] = xml;
                }
            }
        }

        private TiaNetworkReplacer Replacer(bool connects = true) => new TiaNetworkReplacer(
            _engine,
            () => Task.FromResult(new SessionOpenResult(connects, 1, connects ? "" : "No se pudo abrir la sesión con TIA Portal.", connects ? "" : "timeout")),
            _log.Add);

        private ReplaceNetworkInput Input(string block, int index, LadderNetwork network) => new ReplaceNetworkInput
        {
            Platform = Platforms.Tia,
            ProjectPath = _project,
            BlockName = block,
            Index = index,
            Network = network,
        };

        private static LadderNetwork Delay(int preset = 8000, string operand = "Enclavado")
        {
            var network = new LadderNetwork { Title = "Retardo de 8 s" };
            network.Conditions.Add(new LadderCondition { Instruction = LadderInstructions.NormallyOpen, Operand = operand });
            network.Conditions.Add(new LadderCondition { Instruction = LadderInstructions.NormallyClosed, Operand = "Paro" });
            network.Outputs.Add(new LadderOutput { Instruction = LadderInstructions.Ton, Instance = "Retardo", PresetMs = preset });
            return network;
        }

        private static LadderNetwork TagLogic(string coil = LadderInstructions.Coil)
        {
            var network = new LadderNetwork { Title = "Permiso" };
            network.Conditions.Add(new LadderCondition { Instruction = LadderInstructions.NormallyClosed, Operand = "DI_001" });
            network.Outputs.Add(new LadderOutput { Instruction = coil, Operand = "DO_000", Instance = coil == LadderInstructions.Ton ? "Retardo" : null, PresetMs = coil == LadderInstructions.Ton ? 100 : (int?)null });
            return network;
        }

        private List<string> Units(string block) => XDocument.Parse(_engine.Xml[block])
            .Descendants("SW.Blocks.CompileUnit").Select(unit => unit.ToString()).ToList();

        // Scenario 1: only the network asked for changes.
        [Fact]
        public async Task Scenario1_GivenABlockOfThreeNetworks_WhenTheSecondIsReplaced_ThenTheOtherTwoAreIdentical()
        {
            var before = Units("Motor_Retardo");

            var result = await Replacer().ReplaceAsync(Input("Motor_Retardo", 2, Delay()));

            Assert.Empty(result.Errors);
            Assert.True(result.Replaced);
            Assert.Equal(2, result.Index);
            var after = Units("Motor_Retardo");
            Assert.Equal(3, after.Count);
            Assert.Equal(before[0], after[0]);
            Assert.Equal(before[2], after[2]);
            var read = SimaticMlReader.Read(XDocument.Parse(_engine.Xml["Motor_Retardo"]));
            Assert.Equal(ContractJson.Serialize(Delay()), ContractJson.Serialize(read.Networks[1].Network));
            Assert.Equal(new[] { "export:Motor_Retardo", "import", "save" }, _engine.Calls);
            Assert.All(_engine.Files, file => Assert.False(File.Exists(file), "no temporary file is left behind"));
        }

        // Scenario 2: a network outside the model is not touched.
        [Fact]
        public async Task Scenario2_GivenAnObWithANetworkOutsideTheModel_WhenAnotherNetworkIsReplaced_ThenThatOneIsIdentical()
        {
            var read = SimaticMlReader.Read(XDocument.Parse(_engine.Xml["Main"]));
            var kept = read.Networks.First(network => network.Status != NetworkStatus.Converted).Index;
            var replaced = read.Networks.First(network => network.Index != kept).Index;
            var before = Units("Main");

            var result = await Replacer().ReplaceAsync(Input("Main", replaced, TagLogic()));

            Assert.Empty(result.Errors);
            Assert.True(result.Replaced);
            var after = Units("Main");
            Assert.Equal(before[kept - 1], after[kept - 1]);
            var unit = XDocument.Parse(_engine.Xml["Main"]).Descendants("SW.Blocks.CompileUnit").ElementAt(replaced - 1);
            // The operands of an OB are global tags.
            Assert.Equal(new[] { "GlobalVariable" }, unit.Descendants(Flg + "Access").Select(access => (string)access.Attribute("Scope")).Distinct());
            Assert.Contains("DI_001", unit.ToString());
        }

        // Scenario 4: an index that does not exist.
        [Theory]
        [InlineData(0)]
        [InlineData(4)]
        public async Task Scenario4_GivenAnIndexOutsideTheBlock_ThenAStructuredErrorAndNothingChanges(int index)
        {
            var before = _engine.Xml["Motor_Retardo"];

            var result = await Replacer().ReplaceAsync(Input("Motor_Retardo", index, Delay()));

            Assert.False(result.Replaced);
            var error = Assert.Single(result.Errors);
            Assert.Equal("Motor_Retardo", error.Location.Block);
            Assert.Contains("1, 2, 3", error.Message);
            Assert.Equal(before, _engine.Xml["Motor_Retardo"]);
            Assert.DoesNotContain("import", _engine.Calls);
        }

        [Fact]
        public async Task GivenAnOperandTheBlockDoesNotDeclare_ThenTheErrorNamesTheNetworkAndNothingIsImported()
        {
            var result = await Replacer().ReplaceAsync(Input("Motor_Retardo", 2, Delay(operand: "Emergencia")));

            Assert.False(result.Replaced);
            var error = Assert.Single(result.Errors);
            Assert.Contains("Emergencia", error.Message);
            Assert.Equal(2, error.Location.Network);
            Assert.DoesNotContain("import", _engine.Calls);
        }

        [Fact]
        public async Task GivenATimerInANetworkOfAnOb_ThenItIsRejectedBecauseAnObHasNoVariablesOfItsOwn()
        {
            var result = await Replacer().ReplaceAsync(Input("Main", 1, TagLogic(LadderInstructions.Ton)));

            Assert.False(result.Replaced);
            Assert.Contains("TON", Assert.Single(result.Errors).Message);
            Assert.DoesNotContain("import", _engine.Calls);
        }

        [Fact]
        public async Task GivenABlockThatIsMissingADataBlockOrOneThatDoesNotCompile_ThenTheErrorSaysWhich()
        {
            var missing = await Replacer().ReplaceAsync(Input("No_Existe", 1, Delay()));
            Assert.Contains("Motor_Retardo", Assert.Single(missing.Errors).Message);

            var data = await Replacer().ReplaceAsync(Input("Motor_Retardo_01", 1, Delay()));
            Assert.Contains("Motor_Retardo_01", Assert.Single(data.Errors).Message);

            _engine.Add("Roto", "FB", "LAD", null, consistent: false);
            var broken = await Replacer().ReplaceAsync(Input("Roto", 1, Delay()));
            Assert.Contains("no compila", Assert.Single(broken.Errors).Message);
            Assert.Empty(_engine.Calls);
        }

        [Fact]
        public async Task GivenAnotherPlatformAMissingProjectOrNoSession_ThenItIsAnErrorBeforeTouchingTiaPortal()
        {
            var other = Input("Motor_Retardo", 2, Delay());
            other.Platform = Platforms.Logix;
            Assert.Contains("logix", Assert.Single((await Replacer().ReplaceAsync(other)).Errors).Message);

            var missing = Input("Motor_Retardo", 2, Delay());
            missing.ProjectPath = Path.Combine(Path.GetTempPath(), "no-existe.ap20");
            Assert.Contains("no-existe.ap20", Assert.Single((await Replacer().ReplaceAsync(missing)).Errors).Message);

            var closed = await Replacer(connects: false).ReplaceAsync(Input("Motor_Retardo", 2, Delay()));
            Assert.Contains("sesión", Assert.Single(closed.Errors).Message);
            Assert.Empty(_engine.Calls);
        }

        [Fact]
        public async Task GivenTiaPortalRejectsTheImport_ThenTheErrorKeepsTheOriginalTextAndNoFileIsLeft()
        {
            _engine.ImportFailure = "Error when calling method 'Import'.\r\nThe block is know-how protected.";

            var result = await Replacer().ReplaceAsync(Input("Motor_Retardo", 2, Delay()));

            Assert.False(result.Replaced);
            var error = Assert.Single(result.Errors);
            Assert.Contains("TIA Portal", error.Message);
            Assert.Contains("know-how protected", error.OriginalMessage);
            Assert.DoesNotContain("save", _engine.Calls);
            Assert.All(_engine.Files, file => Assert.False(File.Exists(file)));
        }

        [Fact]
        public void TheToolIsPublishedWithTheContractOfTheSchemas()
        {
            var text = PlcMcp.Common.Contract.ContractSchemas.ToolInput("replace_network").GetRawText();
            Assert.Contains("\"index\"", text);
            Assert.Contains("replace_network", TiaNetworkReplacer.Description);
            Assert.Contains("TIA Portal", TiaNetworkReplacer.Description);
        }
    }
}
