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
    /// TESIS-TASK-C5-IMPORTAR-BLOQUE: import_block, list_blocks and add_block_call of mcp-tia
    /// against a simulated engine. The XML of Main below is written for these tests.
    /// </summary>
    public class TiaBlockToolsTests : IDisposable
    {
        private const string OwnMain = @"<?xml version=""1.0"" encoding=""utf-8""?>
<Document>
  <Engineering version=""V20"" />
  <SW.Blocks.OB ID=""0"">
    <AttributeList>
      <Name>Main</Name>
      <Number>1</Number>
      <ProgrammingLanguage>LAD</ProgrammingLanguage>
    </AttributeList>
    <ObjectList>
      <MultilingualText ID=""1"" CompositionName=""Comment"" />
      <SW.Blocks.CompileUnit ID=""2"" CompositionName=""CompileUnits"">
        <AttributeList>
          <NetworkSource />
          <ProgrammingLanguage>LAD</ProgrammingLanguage>
        </AttributeList>
        <ObjectList>
          <MultilingualText ID=""3"" CompositionName=""Title"" />
        </ObjectList>
      </SW.Blocks.CompileUnit>
      <MultilingualText ID=""A"" CompositionName=""Title"" />
    </ObjectList>
  </SW.Blocks.OB>
</Document>";

        private static readonly XNamespace Flg = "http://www.siemens.com/automation/Openness/SW/NetworkSource/FlgNet/v5";

        private readonly string _project = Path.Combine(Path.GetTempPath(), "plcmcp-" + Guid.NewGuid().ToString("N") + ".ap20");
        private readonly List<string> _log = new List<string>();
        private readonly FakeEngine _engine = new FakeEngine();

        public TiaBlockToolsTests()
        {
            File.WriteAllText(_project, "x");
            _engine.Blocks["Main"] = new FakeBlock("OB", "LAD", OwnMain);
        }

        public void Dispose() => File.Delete(_project);

        private sealed class FakeBlock
        {
            public FakeBlock(string kind, string language, string xml)
            {
                Kind = kind;
                Language = language;
                Xml = xml;
            }

            public string Kind { get; }

            public string Language { get; }

            public string Xml { get; }
        }

        private sealed class FakeEngine : ITiaBlockEngine, ITiaCompilerEngine
        {
            public Dictionary<string, FakeBlock> Blocks { get; } = new Dictionary<string, FakeBlock>(StringComparer.OrdinalIgnoreCase);

            public List<string> Calls { get; } = new List<string>();

            public List<TiaCompilerMessage> CompileMessages { get; } = new List<TiaCompilerMessage>();

            public Exception? ImportFailure { get; set; }

            public Exception? OpenFailure { get; set; }

            public List<string> Opened { get; } = new List<string>();

            public string ControllerName(string projectPath) => "6ES7 511-1AK02-0AB0";

            public IReadOnlyList<TiaBlockInfo> ListBlocks(string projectPath)
            {
                Opened.Add(projectPath);
                if (OpenFailure != null)
                {
                    throw OpenFailure;
                }
                return Listed();
            }

            private IReadOnlyList<TiaBlockInfo> Listed() =>
                Blocks.Select((pair, index) => new TiaBlockInfo(pair.Key, pair.Value.Kind, pair.Value.Language, index + 1)).ToList();

            public void ExportBlock(string projectPath, string blockName, string xmlFile)
            {
                Calls.Add("export:" + blockName);
                Assert.False(File.Exists(xmlFile), "Openness does not overwrite an export file");
                File.WriteAllText(xmlFile, Blocks[blockName].Xml);
            }

            public void ImportBlock(string projectPath, string xmlFile)
            {
                if (ImportFailure != null)
                {
                    throw ImportFailure;
                }
                var document = XDocument.Load(xmlFile);
                var block = document.Root!.Elements().Single(element => element.Name.LocalName.StartsWith("SW.Blocks.", StringComparison.Ordinal));
                var name = block.Element("AttributeList")!.Element("Name")!.Value;
                Calls.Add("import:" + name);
                Blocks[name] = new FakeBlock(block.Name.LocalName.Substring("SW.Blocks.".Length), "LAD", document.ToString());
            }

            public void CreateInstanceDb(string projectPath, string functionBlock, string dbName)
            {
                Calls.Add($"instance:{dbName}:{functionBlock}");
                Blocks[dbName] = new FakeBlock("InstanceDB", "DB", "");
            }

            public void Save(string projectPath) => Calls.Add("save");

            public IReadOnlyList<string> CompileTree(string projectPath) => new List<string>();

            public IReadOnlyList<TiaCompilerMessage> Compile(string projectPath)
            {
                Calls.Add("compile");
                return CompileMessages;
            }
        }

        private TiaBlockTools Tools(bool connects = true) =>
            new TiaBlockTools(
                _engine,
                _engine,
                () => Task.FromResult(new SessionOpenResult(connects, 1, connects ? "" : "No se pudo abrir la sesión con TIA Portal.")),
                _log.Add);

        private ImportBlockInput Import(string fixture = "temporizador", bool overwrite = false) => new ImportBlockInput
        {
            Platform = Platforms.Tia,
            ProjectPath = _project,
            Block = SimaticMlWriterTests.Fixture(fixture),
            Overwrite = overwrite,
        };

        private AddBlockCallInput Call(params (string Parameter, string Operand)[] arguments) => new AddBlockCallInput
        {
            Platform = Platforms.Tia,
            ProjectPath = _project,
            TargetBlock = "Main",
            BlockName = "Motor_Retardo",
            InstanceName = "Motor_Retardo_01",
            Arguments = arguments.Select(argument => new BlockArgument { Parameter = argument.Parameter, Operand = argument.Operand }).ToList(),
        };

        private (string, string)[] DefaultArguments() =>
            new[] { ("Arranque", "DI_000"), ("Paro", "DI_001"), ("Motor", "DO_000") };

        private XDocument Main() => XDocument.Parse(_engine.Blocks["Main"].Xml);

        // ---------------------------------------------------------------- import_block

        [Fact]
        public async Task Import_Scenario1_TheBlockIsTranslatedImportedAndSaved()
        {
            var result = await Tools().ImportAsync(Import());

            Assert.Empty(result.Errors);
            Assert.True(result.Imported);
            Assert.Equal("Motor_Retardo", result.BlockName);
            Assert.Equal(new[] { "block:Motor_Retardo" }, result.Created);
            Assert.Equal("FB", _engine.Blocks["Motor_Retardo"].Kind);
            Assert.Contains("TON", _engine.Blocks["Motor_Retardo"].Xml);
            Assert.Equal("save", _engine.Calls.Last());
        }

        [Fact]
        public async Task Import_Scenario3_AnExistingBlockIsNotReplacedWithoutOverwrite()
        {
            await Tools().ImportAsync(Import());
            _engine.Calls.Clear();

            var result = await Tools().ImportAsync(Import());

            Assert.False(result.Imported);
            Assert.Empty(result.Created);
            var error = Assert.Single(result.Errors);
            Assert.Equal("Motor_Retardo", error.Location.Block);
            Assert.Contains("ya existe", error.Message);
            Assert.DoesNotContain(_engine.Calls, call => call.StartsWith("import:", StringComparison.Ordinal));
        }

        [Fact]
        public async Task Import_WithOverwriteTheExistingBlockIsReplaced()
        {
            await Tools().ImportAsync(Import());

            var result = await Tools().ImportAsync(Import(overwrite: true));

            Assert.True(result.Imported);
            Assert.Equal(new[] { "block:Motor_Retardo" }, result.Created);
        }

        [Fact]
        public async Task Import_WhenTiaPortalRejectsTheFileTheManufacturerMessageComesBack()
        {
            _engine.ImportFailure = new InvalidOperationException("Wire with UId '32' references a connection named 'in'.");

            var result = await Tools().ImportAsync(Import());

            Assert.False(result.Imported);
            var error = Assert.Single(result.Errors);
            Assert.Equal(Platforms.Tia, error.Platform);
            Assert.Equal("Motor_Retardo", error.Location.Block);
            Assert.Contains("Wire with UId '32'", error.OriginalMessage);
            Assert.DoesNotContain(_engine.Calls, call => call == "save");
        }

        [Fact]
        public async Task Import_ABlockTheTranslatorCannotWriteIsNotSentToTiaPortal()
        {
            var input = Import();
            input.Block.Networks[0].Outputs[0].Instruction = "JMP";

            var result = await Tools().ImportAsync(input);

            Assert.False(result.Imported);
            Assert.Equal(1, Assert.Single(result.Errors).Location.Network);
            Assert.Empty(_engine.Calls);
        }

        [Fact]
        public async Task Import_ABlockOfAnotherPlatformOrAMissingProjectIsAnError()
        {
            var other = Import();
            other.Platform = Platforms.Logix;
            Assert.Contains("logix", Assert.Single((await Tools().ImportAsync(other)).Errors).Message);

            var missing = Import();
            missing.ProjectPath = _project + ".no";
            Assert.Contains("No existe", Assert.Single((await Tools().ImportAsync(missing)).Errors).Message);
            Assert.Empty(_engine.Calls);
        }

        [Fact]
        public async Task Import_WithoutSessionNothingIsDone()
        {
            var result = await Tools(connects: false).ImportAsync(Import());

            Assert.False(result.Imported);
            Assert.Contains("sesión", Assert.Single(result.Errors).Message);
            Assert.Empty(_engine.Calls);
        }

        // ---------------------------------------------------------------- list_blocks

        [Fact]
        public async Task List_TheKindsOfOpennessBecomeTheKindsOfTheContract()
        {
            _engine.Blocks["Motor_FB"] = new FakeBlock("FB", "LAD", "");
            _engine.Blocks["Calculo"] = new FakeBlock("FC", "SCL", "");
            _engine.Blocks["Motor_DB"] = new FakeBlock("InstanceDB", "DB", "");
            _engine.Blocks["Datos"] = new FakeBlock("GlobalDB", "DB", "");

            var result = await Tools().ListAsync(new ListBlocksInput { Platform = Platforms.Tia, ProjectPath = _project });

            Assert.Empty(result.Errors);
            Assert.Equal(
                new[] { "Main:program:LAD", "Motor_FB:function_block:LAD", "Calculo:function:SCL", "Motor_DB:data_block:DB", "Datos:data_block:DB" },
                result.Blocks.Select(block => $"{block.Name}:{block.Kind}:{block.Language}"));
        }

        // ---------------------------------------------------------------- add_block_call

        [Fact]
        public async Task Call_Scenario1_TheInstanceIsCreatedAndTheCallIsTheLastNetwork()
        {
            await Tools().ImportAsync(Import());
            _engine.Calls.Clear();

            var result = await Tools().AddCallAsync(Call(DefaultArguments()));

            Assert.Empty(result.Errors);
            Assert.True(result.Added);
            Assert.Equal(2, result.Network);
            Assert.Equal(new[] { "instance:Motor_Retardo_01" }, result.Created);
            Assert.Contains("instance:Motor_Retardo_01:Motor_Retardo", _engine.Calls);
            Assert.Equal("save", _engine.Calls.Last());
            // The blocks are compiled first: Openness refuses to export a block that is not compiled.
            Assert.True(_engine.Calls.IndexOf("compile") < _engine.Calls.IndexOf("export:Main"));

            var units = Main().Descendants("SW.Blocks.CompileUnit").ToList();
            Assert.Equal(2, units.Count);
            var call = units[1].Descendants(Flg + "CallInfo").Single();
            Assert.Equal("Motor_Retardo", (string)call.Attribute("Name"));
            Assert.Equal("FB", (string)call.Attribute("BlockType"));
            Assert.Equal("Motor_Retardo_01", (string)call.Element(Flg + "Instance")!.Element(Flg + "Component")!.Attribute("Name"));
            Assert.Equal(
                new[] { "Arranque:Input:Bool", "Paro:Input:Bool", "Motor:Output:Bool" },
                call.Elements(Flg + "Parameter").Select(p => $"{(string)p.Attribute("Name")}:{(string)p.Attribute("Section")}:{(string)p.Attribute("Type")}"));
            Assert.Equal(
                new[] { "DI_000", "DI_001", "DO_000" },
                units[1].Descendants(Flg + "Access").Select(access => (string)access.Descendants(Flg + "Component").Single().Attribute("Name")));
            Assert.All(units[1].Descendants(Flg + "Access"), access => Assert.Equal("GlobalVariable", (string)access.Attribute("Scope")));
        }

        [Fact]
        public async Task Call_Scenario4_TheNetworksThatWereThereStayIdentical()
        {
            await Tools().ImportAsync(Import());
            var before = Main().Descendants("SW.Blocks.CompileUnit").Single().ToString();

            await Tools().AddCallAsync(Call(DefaultArguments()));

            var units = Main().Descendants("SW.Blocks.CompileUnit").ToList();
            Assert.Equal(before, units[0].ToString());
            // The new objects get identifiers no other object of the block uses.
            var ids = Main().Descendants().Attributes("ID").Select(id => (string)id).ToList();
            Assert.Equal(ids.Count, ids.Distinct().Count());
            // The new network goes right after the last one, before the texts of the block.
            Assert.Equal("MultilingualText", units[1].ElementsAfterSelf().First().Name.LocalName);
        }

        [Fact]
        public async Task Call_AnInstanceThatExistsIsReusedAndNotCreatedAgain()
        {
            await Tools().ImportAsync(Import());
            _engine.Blocks["Motor_Retardo_01"] = new FakeBlock("InstanceDB", "DB", "");

            var result = await Tools().AddCallAsync(Call(DefaultArguments()));

            Assert.True(result.Added);
            Assert.Empty(result.Created);
            Assert.DoesNotContain(_engine.Calls, call => call.StartsWith("instance:", StringComparison.Ordinal));
        }

        [Fact]
        public async Task Call_ALiteralArgumentIsAConstantOfTheParameterType()
        {
            await Tools().ImportAsync(Import());

            await Tools().AddCallAsync(Call(("Arranque", "DI_000"), ("Paro", "false"), ("Motor", "DO_000")));

            var constant = Main().Descendants(Flg + "Access").Single(access => (string)access.Attribute("Scope") == "LiteralConstant");
            Assert.Equal("Bool", constant.Descendants(Flg + "ConstantType").Single().Value);
            Assert.Equal("FALSE", constant.Descendants(Flg + "ConstantValue").Single().Value);
        }

        [Fact]
        public async Task Call_AParameterWithoutArgumentIsLeftUnconnected()
        {
            await Tools().ImportAsync(Import());

            var result = await Tools().AddCallAsync(Call(("Arranque", "DI_000"), ("Motor", "DO_000")));

            Assert.True(result.Added);
            var network = Main().Descendants("SW.Blocks.CompileUnit").Last();
            Assert.Equal(2, network.Descendants(Flg + "Access").Count());
            // Measured with TIA Portal V20: a declared parameter without a wire is rejected ("The
            // connection with the name '4' is not connected"), so it gets an explicit open end.
            var open = network.Descendants(Flg + "Wire").Single(wire => wire.Element(Flg + "OpenCon") != null);
            Assert.Equal("Paro", (string)open.Element(Flg + "NameCon")!.Attribute("Name"));
            var ids = network.Descendants().Attributes("UId").Select(id => (string)id).ToList();
            var declared = network.Descendants(Flg + "Wire").Select(wire => (string)wire.Attribute("UId"))
                .Concat(network.Descendants(Flg + "OpenCon").Select(con => (string)con.Attribute("UId")))
                .Concat(network.Descendants(Flg + "Access").Select(access => (string)access.Attribute("UId")))
                .ToList();
            Assert.Equal(declared.Count, declared.Distinct().Count());
            Assert.NotEmpty(ids);
        }

        // Measured with TIA Portal V20: "The value '0' cannot be set for the parameter of the type 'Real'".
        [Theory]
        [InlineData("Real", "0", "LiteralConstant", "0.0")]
        [InlineData("Real", "2.5", "LiteralConstant", "2.5")]
        [InlineData("Int", "7", "LiteralConstant", "7")]
        [InlineData("Bool", "0", "LiteralConstant", "FALSE")]
        [InlineData("Bool", "true", "LiteralConstant", "TRUE")]
        [InlineData("Time", "1500", "TypedConstant", "T#1500MS")]
        public void Call_ALiteralIsWrittenAsTiaPortalExpectsItForTheTypeOfTheParameter(
            string type, string operand, string scope, string expected)
        {
            var target = XDocument.Parse(OwnMain);
            var parameters = new[] { new CallParameter("Valor", "Input", type) };
            var arguments = new[] { new BlockArgument { Parameter = "Valor", Operand = operand } };

            SimaticMlCall.Append(target, "Bloque", "Bloque_01", parameters, arguments);

            var access = target.Descendants(Flg + "Access").Single();
            Assert.Equal(scope, (string)access.Attribute("Scope"));
            Assert.Equal(expected, access.Descendants(Flg + "ConstantValue").Single().Value);
        }

        [Fact]
        public async Task Call_AnArgumentForAParameterTheBlockDoesNotHaveIsAnError()
        {
            await Tools().ImportAsync(Import());
            _engine.Calls.Clear();

            var result = await Tools().AddCallAsync(Call(("Arranque", "DI_000"), ("Velocidad", "AI_000")));

            Assert.False(result.Added);
            Assert.Null(result.Network);
            Assert.Contains("Velocidad", Assert.Single(result.Errors).Message);
            Assert.DoesNotContain(_engine.Calls, call => call.StartsWith("import:", StringComparison.Ordinal));
            Assert.DoesNotContain(_engine.Calls, call => call.StartsWith("instance:", StringComparison.Ordinal));
        }

        [Fact]
        public async Task Call_ATargetOrABlockThatDoesNotExistIsAnError()
        {
            var noBlock = await Tools().AddCallAsync(Call(DefaultArguments()));
            Assert.Contains("Motor_Retardo", Assert.Single(noBlock.Errors).Message);

            await Tools().ImportAsync(Import());
            var input = Call(DefaultArguments());
            input.TargetBlock = "Principal";
            var noTarget = await Tools().AddCallAsync(input);
            Assert.False(noTarget.Added);
            Assert.Contains("Principal", Assert.Single(noTarget.Errors).Message);
        }

        [Fact]
        public async Task Call_WhenTheBlocksDoNotCompileTheCompilerErrorsComeBackAndNothingChanges()
        {
            await Tools().ImportAsync(Import());
            _engine.CompileMessages.Add(new TiaCompilerMessage(
                TiaCompilerMessage.Error, "Network 2", "Tag #NoDeclarado not defined.", new[] { "PLC_1", "Program blocks", "Motor_Retardo (FB1)" }));
            _engine.Calls.Clear();

            var result = await Tools().AddCallAsync(Call(DefaultArguments()));

            Assert.False(result.Added);
            var error = Assert.Single(result.Errors);
            Assert.Equal("Motor_Retardo", error.Location.Block);
            Assert.Equal(2, error.Location.Network);
            Assert.DoesNotContain(_engine.Calls, call => call.StartsWith("export:", StringComparison.Ordinal));
        }

        // ---------------------------------------------------------------- open_project_copy (C5 on an existing project)

        private OpenProjectCopyInput ExistingProject(out string source, out string work)
        {
            var root = Path.Combine(Path.GetTempPath(), "plcmcp-existing-" + Guid.NewGuid().ToString("N"));
            var folder = Path.Combine(root, "planta", "Linea_3");
            Directory.CreateDirectory(folder);
            source = Path.Combine(folder, "Linea_3.ap20");
            File.WriteAllText(source, "proyecto del ingeniero");
            work = Path.Combine(root, "trabajo");
            return new OpenProjectCopyInput { Platform = Platforms.Tia, SourcePath = source, WorkDir = work };
        }

        [Fact]
        public async Task OpenCopy_Scenario1_TheCopyIsOpenedAndTheOriginalIsNeverTouched()
        {
            var input = ExistingProject(out var source, out var work);
            var stamp = File.GetLastWriteTimeUtc(source);

            var result = await Tools().OpenCopyAsync(input);

            Assert.Empty(result.Errors);
            Assert.True(result.Opened);
            Assert.StartsWith(work, result.ProjectPath);
            Assert.EndsWith("Linea_3.ap20", result.ProjectPath);
            Assert.Equal("6ES7 511-1AK02-0AB0", result.Controller);
            Assert.Contains(result.Blocks, block => block.Name == "Main" && block.Kind == BlockKinds.Program);
            // TIA Portal was only ever given the copy.
            Assert.All(_engine.Opened, opened => Assert.Equal(result.ProjectPath, opened));
            Assert.Equal("proyecto del ingeniero", File.ReadAllText(source));
            Assert.Equal(stamp, File.GetLastWriteTimeUtc(source));
            Directory.Delete(Path.GetDirectoryName(work)!, true);
        }

        [Fact]
        public async Task OpenCopy_Scenario3_AProjectThatCannotBeOpenedLeavesNoCopyAndTellsTheEngineer()
        {
            var input = ExistingProject(out var source, out var work);
            _engine.OpenFailure = new InvalidOperationException("The project is protected and cannot be opened.");

            var result = await Tools().OpenCopyAsync(input);

            Assert.False(result.Opened);
            Assert.Null(result.ProjectPath);
            var error = Assert.Single(result.Errors);
            Assert.Contains("protected", error.OriginalMessage);
            Assert.Contains("a mano", error.Message);
            Assert.False(Directory.Exists(work) && Directory.EnumerateFileSystemEntries(work).Any());
            Assert.True(File.Exists(source));
            Directory.Delete(Path.GetDirectoryName(work)!, true);
        }

        [Fact]
        public async Task OpenCopy_AProjectOfAnotherVersionNeverReachesTiaPortal()
        {
            var input = ExistingProject(out var source, out var work);
            var old = Path.ChangeExtension(source, ".ap19");
            File.Move(source, old);
            input.SourcePath = old;

            var result = await Tools().OpenCopyAsync(input);

            Assert.False(result.Opened);
            Assert.Contains("V20", Assert.Single(result.Errors).Message);
            Assert.Empty(_engine.Opened);
            Directory.Delete(Path.GetDirectoryName(Path.GetDirectoryName(old)!)!, true);
        }

        // ---------------------------------------------------------------- compile_project (C3)

        [Fact]
        public async Task Compile_Scenario2_AnErrorOfABlockComesBackWithItsBlockAndItsNetwork()
        {
            _engine.CompileMessages.Add(new TiaCompilerMessage(
                TiaCompilerMessage.Error, "Network 2", "Tag #NoDeclarado not defined.", new[] { "PLC_1", "Program blocks", "Motor_FB (FB1)" }));
            _engine.CompileMessages.Add(new TiaCompilerMessage(
                TiaCompilerMessage.Error, "", "Compiling finished (errors: 1; warnings: 0)", new string[0]));
            var compiler = new TiaProjectCompiler(
                _engine, () => Task.FromResult(new SessionOpenResult(true, 1, "")), _ => new Scope(), _log.Add);

            var result = await compiler.CompileAsync(new CompileProjectInput { ProjectPath = _project });

            Assert.False(result.Success);
            var error = Assert.Single(result.Errors);
            Assert.Equal("Motor_FB", error.Location.Block);
            Assert.Equal(2, error.Location.Network);
            Assert.Equal(PlcErrorKind.Syntax, error.Kind);
            Assert.Contains("NoDeclarado", error.Message);
            Assert.Equal("Tag #NoDeclarado not defined.", error.OriginalMessage);
        }

        private sealed class Scope : IDisposable
        {
            public void Dispose()
            {
            }
        }
    }
}
