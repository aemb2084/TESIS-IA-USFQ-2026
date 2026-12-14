using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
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
    /// TESIS-TASK-C2-FACTIBILIDAD, platform: measures with TIA Portal V20 what can be read from a
    /// project (CPU, modules, IP, tags, block interfaces, logic) and in which form. The project
    /// made by hand in the editor is read from the path of <c>PLC_C2_TIA_PROJECT</c>, always
    /// through a copy; without the variable that measurement is omitted with a notice. Run by hand:
    /// <c>dotnet test servers/tia/PlcMcp.Tia.Tests -p:VSTestTestCaseFilter="FullyQualifiedName~C2Feasibility"</c>.
    /// </summary>
    [Trait("Category", "Platform")]
    public class TiaC2FeasibilityTests : IClassFixture<TiaPlatformFixture>
    {
        /// <summary>Path of the .ap20 the author made by hand in the editor.</summary>
        public const string HandmadeVariable = "PLC_C2_TIA_PROJECT";

        private static readonly XNamespace FlgNet =
            "http://www.siemens.com/automation/Openness/SW/NetworkSource/FlgNet/v5";

        // The part names SimaticMlWriter (C5) emits: anything else is new to the reader.
        private static readonly HashSet<string> WriterParts = new HashSet<string>(StringComparer.Ordinal)
        {
            "Contact", "PContact", "NContact", "O", "Coil", "SCoil", "RCoil", "Eq", "Ne", "Gt", "Ge", "Lt", "Le",
            "TON", "TOF", "CTU", "CTD", "Add", "Sub", "Mul", "Div", "Move",
        };

        private readonly TiaPlatformFixture _fixture;
        private readonly ITestOutputHelper _output;

        public TiaC2FeasibilityTests(TiaPlatformFixture fixture, ITestOutputHelper output)
        {
            _fixture = fixture;
            _output = output;
        }

        private static string Reference(string file) => Path.Combine(
            TiaPlatformFixture.RepoRoot(), "servers", "tia", "PlcMcp.Tia.Tests", "Feasibility", file);

        private async Task<TResult> CallAsync<TResult>(string tool, Func<JsonElement, Task<string>> call, object input)
        {
            using (var arguments = JsonDocument.Parse(ContractJson.Serialize(input)))
            {
                var json = await call(arguments.RootElement);
                _output.WriteLine($"{tool} -> {(json.Length > 900 ? json.Substring(0, 900) + "…" : json)}");
                return ContractJson.Deserialize<TResult>(json);
            }
        }

        private async Task<string> CreateProjectAsync(string name)
        {
            var input = ContractJson.Deserialize<CreateProjectInput>(File.ReadAllText(Path.Combine(
                TiaPlatformFixture.RepoRoot(), "schemas", "fixtures", "create_project.input", "valid", "tia.json")));
            input.ProjectModel.ProjectName = name;
            input.WorkDir = _fixture.Work;
            var created = await CallAsync<CreateProjectResult>("create_project", _fixture.Tools.CreateProjectAsync, input);
            Assert.Empty(created.Errors);
            return created.ProjectPath!;
        }

        private Task<CompileProjectResult> CompileAsync(string project) => CallAsync<CompileProjectResult>(
            "compile_project", _fixture.Tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = project });

        private IReadOnlyList<string> Structure(string project)
        {
            var lines = _fixture.Tools.Reader.DescribeStructure(project);
            foreach (var line in lines)
            {
                _output.WriteLine("structure | " + line);
            }
            return lines;
        }

        /// <summary>Exports a block next to the work folder; null when Openness refuses.</summary>
        private string? TryExport(string project, string block, string label)
        {
            var file = Path.Combine(_fixture.Work, $"{label}-{block}.xml");
            File.Delete(file);
            try
            {
                _fixture.Tools.Blocks.ExportBlock(project, block, file);
                _output.WriteLine($"export {block} -> {file} ({new FileInfo(file).Length} bytes)");
                return file;
            }
            catch (Exception error)
            {
                _output.WriteLine($"export {block} REFUSED -> {error.GetType().FullName}: {error.Message}");
                return null;
            }
        }

        /// <summary>Prints what an exported block holds and what the writer of C5 never emits.</summary>
        private void Report(string file)
        {
            var document = XDocument.Load(file);
            var block = document.Root!.Elements().First(element => element.Name.LocalName.StartsWith("SW.Blocks.", StringComparison.Ordinal));
            var attributes = block.Element("AttributeList")!;
            _output.WriteLine($"  root <{block.Name.LocalName}> language={(string?)attributes.Element("ProgrammingLanguage")}");
            foreach (var section in attributes.Descendants().Where(element => element.Name.LocalName == "Section"))
            {
                var members = section.Elements().Where(element => element.Name.LocalName == "Member")
                    .Select(member => $"{(string?)member.Attribute("Name")}:{(string?)member.Attribute("Datatype")}");
                _output.WriteLine($"  interface {(string?)section.Attribute("Name")}: {string.Join(", ", members)}");
            }
            var number = 0;
            foreach (var unit in block.Descendants("SW.Blocks.CompileUnit"))
            {
                number++;
                var unitAttributes = unit.Element("AttributeList")!;
                var source = unitAttributes.Element("NetworkSource")?.Elements().FirstOrDefault();
                var language = (string?)unitAttributes.Element("ProgrammingLanguage");
                if (source == null)
                {
                    _output.WriteLine($"  network {number} [{language}]: empty");
                    continue;
                }
                _output.WriteLine($"  network {number} [{language}]: <{source.Name.LocalName}> xmlns={source.Name.NamespaceName}");
                if (source.Name != FlgNet + "FlgNet")
                {
                    var text = source.ToString();
                    _output.WriteLine("    " + (text.Length > 1500 ? text.Substring(0, 1500) + "…" : text));
                    continue;
                }
                var parts = source.Descendants(FlgNet + "Part").ToList();
                var names = parts.GroupBy(part => (string)part.Attribute("Name")!).Select(group => $"{group.Key}x{group.Count()}");
                _output.WriteLine("    parts: " + string.Join(", ", names));
                var unknown = parts.Select(part => (string)part.Attribute("Name")!).Where(name => !WriterParts.Contains(name)).Distinct().ToList();
                _output.WriteLine("    parts the C5 writer never emits: " + (unknown.Count == 0 ? "none" : string.Join(", ", unknown)));
                _output.WriteLine("    calls: " + string.Join(", ", source.Descendants(FlgNet + "CallInfo").Select(call => (string?)call.Attribute("Name") + "/" + (string?)call.Attribute("BlockType"))));
                _output.WriteLine("    access scopes: " + string.Join(", ", source.Descendants(FlgNet + "Access").GroupBy(access => (string?)access.Attribute("Scope")).Select(group => $"{group.Key}x{group.Count()}")));
                _output.WriteLine("    negated pins: " + string.Join(", ", source.Descendants(FlgNet + "Negated").Select(negated => (string?)negated.Parent!.Attribute("Name") + "." + (string?)negated.Attribute("Name"))));
                var wires = source.Descendants(FlgNet + "Wire").ToList();
                _output.WriteLine($"    wires: {wires.Count}, with more than two ends: {wires.Count(wire => wire.Elements().Count() > 2)}, "
                    + $"open ends: {wires.Count(wire => wire.Elements().Any(end => end.Name.LocalName == "OpenCon"))}, "
                    + $"from the power rail: {wires.Count(wire => wire.Elements().Any(end => end.Name.LocalName == "Powerrail"))}");
                _output.WriteLine("    template values: " + string.Join(", ", parts.SelectMany(part => part.Elements(FlgNet + "TemplateValue")
                    .Select(value => $"{(string?)part.Attribute("Name")}.{(string?)value.Attribute("Name")}={value.Value}")).Distinct()));
            }
        }

        private static Dictionary<string, string> Hashes(string folder)
        {
            var hashes = new Dictionary<string, string>();
            using (var sha = SHA256.Create())
            {
                foreach (var file in Directory.GetFiles(folder, "*", SearchOption.AllDirectories).OrderBy(f => f, StringComparer.Ordinal))
                {
                    hashes[file.Substring(folder.Length)] = BitConverter.ToString(sha.ComputeHash(File.ReadAllBytes(file)))
                        + "|" + File.GetLastWriteTimeUtc(file).Ticks;
                }
            }
            return hashes;
        }

        // Scenario 1: the structure of a project create_project made is read back through
        // Openness: CPU, modules with their slot, IP, tags with their address and, after a block
        // of C5 is imported, its interface.
        [Fact]
        public async Task C2Feasibility_Scenario1_TheStructureOfACreatedProjectIsReadBack()
        {
            var project = await CreateProjectAsync("C2_Estructura");
            var block = SimaticMlWriterTests.Fixture("arranque_paro");
            Assert.True((await CallAsync<ImportBlockResult>("import_block", _fixture.Tools.ImportBlockAsync,
                new ImportBlockInput { Platform = Platforms.Tia, ProjectPath = project, Block = block })).Imported);
            Assert.True((await CompileAsync(project)).Success);

            var lines = Structure(project);

            Assert.Contains(lines, line => line.StartsWith("cpu |", StringComparison.Ordinal) && line.Contains("6ES7 511-1AK02-0AB0"));
            Assert.Contains(lines, line => line.StartsWith("module | 2 |", StringComparison.Ordinal) && line.Contains("6ES7 521-1BH00-0AB0"));
            Assert.Contains(lines, line => line.StartsWith("module | 3 |", StringComparison.Ordinal) && line.Contains("6ES7 522-1BH01-0AB0"));
            Assert.Contains(lines, line => line.StartsWith("ip |", StringComparison.Ordinal) && line.Contains("192.168.1.10"));
            foreach (var tag in new[] { "DI_000", "DI_001", "DO_000" })
            {
                Assert.Contains(lines, line => line.StartsWith("tag |", StringComparison.Ordinal) && line.Contains("| " + tag + " |") && line.Contains("%"));
            }
            Assert.Contains(lines, line => line.StartsWith("block |", StringComparison.Ordinal) && line.Contains(block.Name));

            // The interface of an FB is not an Openness object: it is read from its export.
            var exported = TryExport(project, block.Name, "c2-estructura");
            Assert.NotNull(exported);
            Report(exported!);
            var sections = XDocument.Load(exported!).Descendants().Where(element => element.Name.LocalName == "Section")
                .ToDictionary(section => (string)section.Attribute("Name")!, section => section.Elements()
                    .Where(element => element.Name.LocalName == "Member").Select(member => (string)member.Attribute("Name")!).ToList());
            Assert.Equal(block.Interface.Inputs.Select(variable => variable.Name), sections["Input"]);
            Assert.Equal(block.Interface.Outputs.Select(variable => variable.Name), sections["Output"]);
        }

        // Scenarios 2 and 3 with the project the author made by hand in the editor: every block
        // is exported from a copy and the forms the C5 writer never emits are listed.
        [Fact]
        public async Task C2Feasibility_Scenario2_3_TheHandmadeProjectIsExportedFromACopy()
        {
            var source = Environment.GetEnvironmentVariable(HandmadeVariable);
            if (string.IsNullOrEmpty(source) || !File.Exists(source))
            {
                _output.WriteLine($"OMITTED: {HandmadeVariable} does not point to a project. The handmade forms were not measured.");
                return;
            }
            var folder = Path.GetDirectoryName(source)!;
            var before = Hashes(folder);

            var opened = await CallAsync<OpenProjectCopyResult>("open_project_copy", _fixture.Tools.OpenProjectCopyAsync,
                new OpenProjectCopyInput { Platform = Platforms.Tia, SourcePath = source!, WorkDir = Path.Combine(_fixture.Work, "hecho-a-mano") });
            _output.WriteLine("open_project_copy errors: " + string.Join(" | ", opened.Errors.Select(error => error.Message + " «" + error.OriginalMessage + "»")));
            Assert.True(opened.Opened);
            var copy = opened.ProjectPath!;

            var compiled = await CompileAsync(copy);
            _output.WriteLine($"the copy compiles: {compiled.Success}, errors {compiled.Errors.Count}");
            Structure(copy);

            var exported = 0;
            foreach (var block in _fixture.Tools.Blocks.ListBlocks(copy))
            {
                _output.WriteLine("block " + block);
                var file = TryExport(copy, block.Name, "hecho-a-mano");
                if (file != null)
                {
                    exported++;
                    Report(file);
                }
            }

            Assert.True(exported > 0);
            Assert.Equal(before, Hashes(folder));
        }

        // Scenario 3 without the editor: an own FC in SCL is generated from an external source
        // and exported, to see what Openness returns for a block that is not Ladder.
        [Fact]
        public async Task C2Feasibility_Scenario3_AnSclBlockIsExportedAsStructuredText()
        {
            var project = await CreateProjectAsync("C2_Scl");
            _fixture.Tools.Reader.GenerateBlocksFromSource(project, Reference("Escalar_FC.scl"));
            Assert.True((await CompileAsync(project)).Success);

            var listed = _fixture.Tools.Blocks.ListBlocks(project);
            _output.WriteLine("blocks: " + string.Join(", ", listed.Select(block => block.ToString())));
            Assert.Contains(listed, block => block.Name == "Escalar_FC" && block.Kind == "FC" && block.Language == "SCL");

            var exported = TryExport(project, "Escalar_FC", "c2-scl");
            Assert.NotNull(exported);
            Report(exported!);
            Assert.DoesNotContain(XDocument.Load(exported!).Descendants(), element => element.Name == FlgNet + "FlgNet");
        }

        // What a project that does not compile gives: the structure, and whether the block with
        // the error and the other blocks can still be exported.
        [Fact]
        public async Task C2Feasibility_AProjectThatDoesNotCompileIsMeasured()
        {
            var project = await CreateProjectAsync("C2_No_Compila");
            Assert.True((await CompileAsync(project)).Success);
            _fixture.Tools.Blocks.ImportBlock(project, Reference("Motor_FB_error.xml"));
            var compiled = await CompileAsync(project);
            Assert.False(compiled.Success);

            var lines = Structure(project);
            Assert.Contains(lines, line => line.StartsWith("block |", StringComparison.Ordinal) && line.Contains("Motor_FB"));
            var broken = TryExport(project, "Motor_FB", "c2-no-compila");
            var main = TryExport(project, "Main", "c2-no-compila");
            _output.WriteLine($"with compiler errors: export of the block with the error {(broken == null ? "refused" : "works")}, "
                + $"export of Main {(main == null ? "refused" : "works")}");
        }
    }
}
