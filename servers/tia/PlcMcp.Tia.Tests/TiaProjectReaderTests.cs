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
    /// TESIS-TASK-C2-LEER-ESTRUCTURA: read_project of mcp-tia against a simulated engine. The
    /// hardware lines are those measured in TESIS-TASK-C2-FACTIBILIDAD; the block XML files are
    /// the exports of own blocks kept in <c>Feasibility/</c>.
    /// </summary>
    public class TiaProjectReaderTests : IDisposable
    {
        private readonly string _project = Path.Combine(Path.GetTempPath(), "plcmcp-" + Guid.NewGuid().ToString("N") + ".ap20");
        private readonly List<string> _log = new List<string>();
        private readonly FakeEngine _engine = new FakeEngine();

        public TiaProjectReaderTests() => File.WriteAllText(_project, "x");

        public void Dispose() => File.Delete(_project);

        private static string Exported(string folder, string file) => File.ReadAllText(Path.Combine(
            TiaPlatformFixture.RepoRoot(), "servers", "tia", "PlcMcp.Tia.Tests", "Feasibility", folder, file));

        private sealed class FakeEngine : ITiaReadEngine, ITiaBlockEngine
        {
            public TiaHardware Hardware { get; set; } = new TiaHardware("PLC_1", "OrderNumber:6ES7 511-1AK02-0AB0/V2.9", "192.168.1.10");

            public List<TiaBlockInfo> Listed { get; } = new List<TiaBlockInfo>();

            public Dictionary<string, string> Xml { get; } = new Dictionary<string, string>();

            public List<string> Calls { get; } = new List<string>();

            public Exception? ReadFailure { get; set; }

            public TiaHardware ReadHardware(string projectPath)
            {
                Calls.Add("hardware");
                if (ReadFailure != null)
                {
                    throw ReadFailure;
                }
                return Hardware;
            }

            public IReadOnlyList<string> DescribeStructure(string projectPath) => new List<string>();

            public void GenerateBlocksFromSource(string projectPath, string sourceFile) => Calls.Add("generate");

            public IReadOnlyList<TiaBlockInfo> ListBlocks(string projectPath) => Listed;

            public void ExportBlock(string projectPath, string blockName, string xmlFile)
            {
                Calls.Add("export:" + blockName);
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
        }

        private TiaProjectReader Reader(bool connects = true) => new TiaProjectReader(
            _engine,
            _engine,
            () => Task.FromResult(new SessionOpenResult(connects, 1, connects ? "" : "No se pudo abrir la sesión con TIA Portal.", connects ? "" : "timeout")),
            _log.Add);

        private ReadProjectInput Input(string? path = null) =>
            new ReadProjectInput { Platform = Platforms.Tia, ProjectPath = path ?? _project };

        // Scenario 1: controller, modules and tags come back with the names of the project model.
        [Fact]
        public async Task Scenario1_ControllerModulesAndTagsMatchTheProjectModel()
        {
            _engine.Hardware.Modules.Add(new TiaModuleInfo(2, "DI_Slot02", "OrderNumber:6ES7 521-1BH00-0AB0/V2.2"));
            _engine.Hardware.Modules.Add(new TiaModuleInfo(3, "DO_Slot03", "OrderNumber:6ES7 522-1BH01-0AB0/V1.1"));
            _engine.Hardware.Tags.Add(new TiaTagInfo("Senales", "DI_000", "Bool", "%I0.0"));
            _engine.Hardware.Tags.Add(new TiaTagInfo("Senales", "DO_000", "Bool", "%Q0.0"));

            var result = await Reader().ReadAsync(Input());

            Assert.Empty(result.Errors);
            Assert.Equal("PLC_1", result.Controller!.Name);
            Assert.Equal("6ES7 511-1AK02-0AB0", result.Controller.CatalogRef);
            Assert.Equal("V2.9", result.Controller.Firmware);
            Assert.Equal("192.168.1.10", result.Controller.Ip);
            Assert.Equal(new[] { 2, 3 }, result.Modules.Select(module => module.Slot));
            Assert.Equal(new[] { "6ES7 521-1BH00-0AB0", "6ES7 522-1BH01-0AB0" }, result.Modules.Select(module => module.CatalogRef));
            Assert.Equal("DI_Slot02", result.Modules[0].Name);
            var tag = result.Tags[0];
            Assert.Equal(("DI_000", "Bool", "%I0.0", TagScopes.Controller), (tag.Name, tag.Type, tag.Address, tag.Scope));
            Assert.Equal("%Q0.0", result.Tags[1].Address);
        }

        // Scenario 2: the interface of a block of C5 is read from its export and matches the
        // ladder_block that was imported.
        [Fact]
        public async Task Scenario2_TheInterfaceOfABlockIsReadFromItsExport()
        {
            var imported = SimaticMlWriterTests.Fixture("arranque_paro");
            _engine.Listed.Add(new TiaBlockInfo("Main", "OB", "LAD", 1));
            _engine.Listed.Add(new TiaBlockInfo(imported.Name, "FB", "LAD", 1));
            _engine.Xml["Main"] = Exported("handmade", "Main.xml");
            _engine.Xml[imported.Name] = Exported("exported", "Motor_Arranque_Paro.xml");

            var result = await Reader().ReadAsync(Input());

            Assert.Empty(result.Errors);
            var block = result.Blocks.Single(candidate => candidate.Name == imported.Name);
            Assert.Equal((BlockKinds.FunctionBlock, "LAD"), (block.Kind, block.Language));
            Assert.Equal(imported.Interface.Inputs.Select(variable => variable.Name), block.Interface!.Inputs.Select(variable => variable.Name));
            Assert.Equal(imported.Interface.Outputs.Select(variable => variable.Name), block.Interface.Outputs.Select(variable => variable.Name));
            Assert.All(block.Interface.Inputs, variable => Assert.Equal("Bool", variable.Type));
            Assert.Null(block.Note);
            var main = result.Blocks.Single(candidate => candidate.Name == "Main");
            Assert.Equal(BlockKinds.Program, main.Kind);
            Assert.Equal(new[] { "Initial_Call", "Remanence" }, main.Interface!.Inputs.Select(variable => variable.Name));
        }

        [Fact]
        public void TheInterfaceOfAFunctionKeepsItsReturnValueAndTheStaticsOfAnFbItsTypes()
        {
            var function = SimaticMlInterface.Read(XDocument.Parse(Exported("exported", "Escalar_FC.xml")));
            Assert.Equal(new[] { "Crudo:Int", "Minimo:Real", "Maximo:Real" }, function.Inputs.Select(variable => variable.Name + ":" + variable.Type));
            Assert.Equal("Ret_Val:Real", function.Outputs.Select(variable => variable.Name + ":" + variable.Type).Single());

            // The members of a timer instance are not variables of the block.
            var block = SimaticMlInterface.Read(XDocument.Load(Path.Combine(
                TiaPlatformFixture.RepoRoot(), "servers", "tia", "PlcMcp.Tia.Tests", "Feasibility", "Motor_FB.xml")));
            Assert.Equal(new[] { "Enclavado:Bool", "Retardo:TON_TIME" }, block.Statics.Select(variable => variable.Name + ":" + variable.Type));
        }

        // A block that does not compile cannot be exported (measured): it is listed without
        // interface and with the reason, and Openness is not asked for it.
        [Fact]
        public async Task ABlockThatIsNotConsistentIsListedWithoutInterfaceAndWithTheReason()
        {
            _engine.Listed.Add(new TiaBlockInfo("Motor_FB", "FB", "LAD", 1, consistent: false));

            var result = await Reader().ReadAsync(Input());

            Assert.Empty(result.Errors);
            var block = Assert.Single(result.Blocks);
            Assert.Null(block.Interface);
            Assert.Contains("no compila", block.Note);
            Assert.DoesNotContain("export:Motor_FB", _engine.Calls);
        }

        [Fact]
        public async Task ABlockOpennessRefusesToExportKeepsTheManufacturerMessageAndTheRestIsRead()
        {
            _engine.Listed.Add(new TiaBlockInfo("Protegido", "FB", "LAD", 1));
            _engine.Listed.Add(new TiaBlockInfo("Main", "OB", "LAD", 1));
            _engine.Xml["Main"] = Exported("handmade", "Main.xml");

            var result = await Reader().ReadAsync(Input());

            Assert.Empty(result.Errors);
            var refused = result.Blocks.Single(block => block.Name == "Protegido");
            Assert.Null(refused.Interface);
            Assert.Contains("know-how protected", refused.Note);
            Assert.DoesNotContain("\n", refused.Note);
            Assert.NotNull(result.Blocks.Single(block => block.Name == "Main").Interface);
        }

        [Fact]
        public async Task ADataBlockIsListedWithoutInterfaceAndIsNotExported()
        {
            _engine.Listed.Add(new TiaBlockInfo("Motor_DB", "InstanceDB", "DB", 1));

            var result = await Reader().ReadAsync(Input());

            var block = Assert.Single(result.Blocks);
            Assert.Equal(BlockKinds.DataBlock, block.Kind);
            Assert.Null(block.Interface);
            Assert.Null(block.Note);
            Assert.DoesNotContain(_engine.Calls, call => call.StartsWith("export:", StringComparison.Ordinal));
        }

        // Scenario 3, measured with the author's project: a compact CPU has no modules, its
        // interface has no subnet and a tag can be of a user type.
        [Fact]
        public async Task Scenario3_AProjectTheProductDidNotCreateIsReadAsItIs()
        {
            _engine.Hardware = new TiaHardware("G2_PLC_1", "OrderNumber:6ES7 212-1BG50-0XB0/V1.0", "192.168.0.1");
            _engine.Hardware.Tags.Add(new TiaTagInfo("Default tag table", "CONTROL", "\"ON_OFF\"", "%I0.0"));

            var result = await Reader().ReadAsync(Input());

            Assert.Empty(result.Errors);
            Assert.Equal("6ES7 212-1BG50-0XB0", result.Controller!.CatalogRef);
            Assert.Empty(result.Modules);
            Assert.Equal("\"ON_OFF\"", result.Tags.Single().Type);
        }

        [Fact]
        public async Task AControllerWithoutIpOrWithAnotherIdentifierIsStillRead()
        {
            _engine.Hardware = new TiaHardware("PLC_1", "System:Device.S71500", null);

            var result = await Reader().ReadAsync(Input());

            Assert.Null(result.Controller!.Ip);
            Assert.Equal("System:Device.S71500", result.Controller.CatalogRef);
            Assert.Equal("", result.Controller.Firmware);
        }

        // read_project never changes the project.
        [Fact]
        public async Task ReadingNeverImportsCreatesOrSaves()
        {
            _engine.Listed.Add(new TiaBlockInfo("Main", "OB", "LAD", 1));
            _engine.Xml["Main"] = Exported("handmade", "Main.xml");

            await Reader().ReadAsync(Input());

            Assert.All(_engine.Calls, call => Assert.True(call == "hardware" || call.StartsWith("export:", StringComparison.Ordinal), call));
        }

        // Scenario 4: what cannot be read comes back as one structured error, without a partial structure.
        [Fact]
        public async Task Scenario4_AProjectThatDoesNotExistIsAnErrorAndTiaPortalIsNotAsked()
        {
            var result = await Reader().ReadAsync(Input(Path.Combine(Path.GetTempPath(), "no-existe.ap20")));

            var error = Assert.Single(result.Errors);
            Assert.Equal(Platforms.Tia, error.Platform);
            Assert.Contains("no-existe.ap20", error.Message);
            Assert.Null(result.Controller);
            Assert.Empty(_engine.Calls);
        }

        [Fact]
        public async Task Scenario4_AProjectTiaPortalCannotOpenKeepsTheOriginalMessageAndNothingPartial()
        {
            _engine.Listed.Add(new TiaBlockInfo("Main", "OB", "LAD", 1));
            _engine.ReadFailure = new InvalidOperationException("The project was created with a newer version.");

            var result = await Reader().ReadAsync(Input());

            var error = Assert.Single(result.Errors);
            Assert.Contains("leer el proyecto", error.Message);
            Assert.Contains("newer version", error.OriginalMessage);
            Assert.Null(result.Controller);
            Assert.Empty(result.Blocks);
        }

        [Fact]
        public async Task Scenario4_AnotherPlatformOrNoSessionIsAnError()
        {
            var other = await Reader().ReadAsync(new ReadProjectInput { Platform = Platforms.Logix, ProjectPath = _project });
            Assert.Contains("logix", Assert.Single(other.Errors).Message);

            var closed = await Reader(connects: false).ReadAsync(Input());
            var error = Assert.Single(closed.Errors);
            Assert.Contains("sesión", error.Message);
            Assert.Equal("timeout", error.OriginalMessage);
            Assert.Empty(_engine.Calls);
        }
    }
}
