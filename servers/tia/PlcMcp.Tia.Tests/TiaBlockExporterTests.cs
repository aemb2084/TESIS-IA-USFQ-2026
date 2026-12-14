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
    /// TESIS-TASK-C2-EXPORTAR-BLOQUE: export_block of mcp-tia against a simulated engine. The
    /// block XML files are the exports of own blocks kept in <c>Feasibility/</c>.
    /// </summary>
    public class TiaBlockExporterTests : IDisposable
    {
        private readonly string _project = Path.Combine(Path.GetTempPath(), "plcmcp-" + Guid.NewGuid().ToString("N") + ".ap20");
        private readonly List<string> _log = new List<string>();
        private readonly FakeEngine _engine = new FakeEngine();

        public TiaBlockExporterTests() => File.WriteAllText(_project, "x");

        public void Dispose() => File.Delete(_project);

        private static string Exported(string folder, string file) => File.ReadAllText(Path.Combine(
            TiaPlatformFixture.RepoRoot(), "servers", "tia", "PlcMcp.Tia.Tests", "Feasibility", folder, file));

        private sealed class FakeEngine : ITiaBlockEngine
        {
            public List<TiaBlockInfo> Listed { get; } = new List<TiaBlockInfo>();

            public Dictionary<string, string> Xml { get; } = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);

            public List<string> Calls { get; } = new List<string>();

            /// <summary>The files this engine was asked to export to.</summary>
            public List<string> Files { get; } = new List<string>();

            public IReadOnlyList<TiaBlockInfo> ListBlocks(string projectPath) => Listed;

            public void ExportBlock(string projectPath, string blockName, string xmlFile)
            {
                Calls.Add("export:" + blockName);
                Files.Add(xmlFile);
                Assert.False(File.Exists(xmlFile), "Openness does not overwrite an export file");
                if (!Xml.TryGetValue(blockName, out var xml))
                {
                    throw new InvalidOperationException("Error when calling method 'Export'.\r\nThe block is know-how protected.");
                }
                File.WriteAllText(xmlFile, xml);
            }

            public void ImportBlock(string projectPath, string xmlFile) => Calls.Add("import");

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

        private TiaBlockExporter Exporter(bool connects = true) => new TiaBlockExporter(
            _engine,
            () => Task.FromResult(new SessionOpenResult(connects, 1, connects ? "" : "No se pudo abrir la sesión con TIA Portal.", connects ? "" : "timeout")),
            _log.Add);

        private ExportBlockInput Input(string block, string? path = null) =>
            new ExportBlockInput { Platform = Platforms.Tia, ProjectPath = path ?? _project, BlockName = block };

        // Scenario 1: a block of the product comes back as the ladder_block that was imported.
        [Fact]
        public async Task Scenario1_ABlockOfTheProductComesBackAsItsLadderBlock()
        {
            _engine.Add("Motor_Arranque_Paro", "FB", "LAD", Exported("exported", "Motor_Arranque_Paro.xml"));

            var result = await Exporter().ExportAsync(Input("motor_arranque_paro"));

            Assert.Empty(result.Errors);
            Assert.Equal(("Motor_Arranque_Paro", BlockKinds.FunctionBlock, "LAD"), (result.Name, result.Kind, result.Language));
            Assert.Equal(ContractJson.Serialize(SimaticMlWriterTests.Fixture("arranque_paro")), ContractJson.Serialize(result.Block!));
            var network = Assert.Single(result.Networks);
            Assert.Equal((1, NetworkStatus.Converted), (network.Index, network.Status));
            Assert.Equal(new[] { "Arranque:Bool", "Paro:Bool" }, result.Interface!.Inputs.Select(variable => variable.Name + ":" + variable.Type));
        }

        // Scenario 2: a block that is not Ladder is returned unsupported with its text, without error.
        [Fact]
        public async Task Scenario2_ABlockInSclIsUnsupportedWithItsTextAndWithoutError()
        {
            _engine.Add("Escalar_FC", "FC", "SCL", Exported("exported", "Escalar_FC.xml"));

            var result = await Exporter().ExportAsync(Input("Escalar_FC"));

            Assert.Empty(result.Errors);
            Assert.Equal((BlockKinds.Function, "SCL"), (result.Kind, result.Language));
            Assert.Null(result.Block);
            var network = Assert.Single(result.Networks);
            Assert.Equal(NetworkStatus.Unsupported, network.Status);
            Assert.Contains("END_IF;", network.Source);
        }

        // An OB of the author: the call is unsupported with its XML and the empty network is empty.
        [Fact]
        public async Task AnObWithACallIsReturnedNetworkByNetwork()
        {
            _engine.Add("Main", "OB", "LAD", Exported("handmade", "Main.xml"));

            var result = await Exporter().ExportAsync(Input("Main"));

            Assert.Empty(result.Errors);
            Assert.Equal(BlockKinds.Program, result.Kind);
            Assert.Equal(new[] { NetworkStatus.Unsupported, NetworkStatus.Empty }, result.Networks.Select(network => network.Status));
            Assert.Null(result.Block);
            Assert.Equal(new[] { "Initial_Call", "Remanence" }, result.Interface!.Inputs.Select(variable => variable.Name));
        }

        // Scenario 4: a block that does not exist names the ones that do.
        [Fact]
        public async Task Scenario4_ABlockThatDoesNotExistIsAnErrorWithTheAvailableNames()
        {
            _engine.Add("Main", "OB", "LAD", null);
            _engine.Add("Motor_FB", "FB", "LAD", null);

            var result = await Exporter().ExportAsync(Input("No_Existe"));

            var error = Assert.Single(result.Errors);
            Assert.Contains("No_Existe", error.Message);
            Assert.Contains("Main, Motor_FB", error.Message);
            Assert.Equal("No_Existe", result.Name);
            Assert.Null(result.Kind);
            Assert.Empty(result.Networks);
            Assert.DoesNotContain(_engine.Calls, call => call.StartsWith("export:", StringComparison.Ordinal));
        }

        // A block that does not compile cannot be exported (measured): the error says what to do.
        [Fact]
        public async Task ABlockThatDoesNotCompileIsAStructuredErrorAndOpennessIsNotAsked()
        {
            _engine.Add("Motor_FB", "FB", "LAD", null, consistent: false);

            var result = await Exporter().ExportAsync(Input("Motor_FB"));

            var error = Assert.Single(result.Errors);
            Assert.Contains("no compila", error.Message);
            Assert.Equal("Motor_FB", error.Location.Block);
            Assert.Equal(BlockKinds.FunctionBlock, result.Kind);
            Assert.Empty(result.Networks);
            Assert.Empty(_engine.Calls);
        }

        [Fact]
        public async Task ABlockOpennessRefusesToExportKeepsTheManufacturerMessage()
        {
            _engine.Add("Protegido", "FB", "LAD", null);

            var result = await Exporter().ExportAsync(Input("Protegido"));

            var error = Assert.Single(result.Errors);
            Assert.Contains("Protegido", error.Message);
            Assert.Contains("know-how protected", error.OriginalMessage);
            Assert.Empty(result.Networks);
        }

        [Fact]
        public async Task ADataBlockHasNoLogicToExport()
        {
            _engine.Add("Motor_DB", "InstanceDB", "DB", null);

            var result = await Exporter().ExportAsync(Input("Motor_DB"));

            Assert.Contains("no tiene lógica", Assert.Single(result.Errors).Message);
            Assert.Equal(BlockKinds.DataBlock, result.Kind);
            Assert.Empty(_engine.Calls);
        }

        // export_block never changes the project and leaves no file behind.
        [Fact]
        public async Task ExportingNeverImportsOrSavesAndLeavesNoTemporaryFile()
        {
            _engine.Add("Main", "OB", "LAD", Exported("handmade", "Main.xml"));
            await Exporter().ExportAsync(Input("Main"));

            Assert.Equal(new[] { "export:Main" }, _engine.Calls);
            // Its own file, not a count of the folder: other tests write there at the same time.
            Assert.False(File.Exists(Assert.Single(_engine.Files)));
        }

        [Fact]
        public async Task AnotherPlatformAMissingProjectOrNoSessionIsAnError()
        {
            var other = await Exporter().ExportAsync(new ExportBlockInput { Platform = Platforms.Logix, ProjectPath = _project, BlockName = "Main" });
            Assert.Contains("logix", Assert.Single(other.Errors).Message);

            var missing = await Exporter().ExportAsync(Input("Main", Path.Combine(Path.GetTempPath(), "no-existe.ap20")));
            Assert.Contains("no-existe.ap20", Assert.Single(missing.Errors).Message);

            var closed = await Exporter(connects: false).ExportAsync(Input("Main"));
            Assert.Contains("sesión", Assert.Single(closed.Errors).Message);
            Assert.Empty(_engine.Calls);
        }
    }
}
