using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text.Json;
using System.Threading.Tasks;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Ladder;
using Xunit;
using Xunit.Abstractions;

namespace PlcMcp.Tia.Tests
{
    /// <summary>
    /// TESIS-TASK-C2-EXPORTAR-BLOQUE, platform: export_block of mcp-tia with TIA Portal V20. The
    /// existing project is the one of <c>PLC_C2_TIA_PROJECT</c>, read through a copy. Run by hand:
    /// <c>dotnet test servers/tia/PlcMcp.Tia.Tests -p:VSTestTestCaseFilter="FullyQualifiedName~C2ExportBlock"</c>.
    /// </summary>
    [Trait("Category", "Platform")]
    public class TiaC2ExportBlockPlatformTests : IClassFixture<TiaPlatformFixture>
    {
        private static readonly string[] Fixtures =
        {
            "arranque_paro", "temporizador", "contador", "comparacion", "aritmetica", "ramas_anidadas", "todas_las_instrucciones",
        };

        private readonly TiaPlatformFixture _fixture;
        private readonly ITestOutputHelper _output;

        public TiaC2ExportBlockPlatformTests(TiaPlatformFixture fixture, ITestOutputHelper output)
        {
            _fixture = fixture;
            _output = output;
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

        private async Task<string> CreateProjectAsync(string name)
        {
            var input = ContractJson.Deserialize<CreateProjectInput>(File.ReadAllText(Path.Combine(
                TiaPlatformFixture.RepoRoot(), "schemas", "fixtures", "create_project.input", "valid", "tia.json")));
            input.ProjectModel.ProjectName = name;
            input.WorkDir = _fixture.Work;
            return (await CallAsync<CreateProjectResult>("create_project", _fixture.Tools.CreateProjectAsync, input)).ProjectPath!;
        }

        private Task<ExportBlockResult> ExportAsync(string project, string block, int show = 600) => CallAsync<ExportBlockResult>(
            "export_block", _fixture.Tools.ExportBlockAsync, new ExportBlockInput { Platform = Platforms.Tia, ProjectPath = project, BlockName = block }, show);

        private Task<CompileProjectResult> CompileAsync(string project) => CallAsync<CompileProjectResult>(
            "compile_project", _fixture.Tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = project });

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

        // Scenario 1: every fixture imported with import_block comes back from TIA Portal as the
        // same ladder_block.
        [Fact]
        public async Task C2ExportBlock_Scenario1_EveryImportedBlockComesBackEqualFromTiaPortal()
        {
            var project = await CreateProjectAsync("C2_Exportar");
            var blocks = Fixtures.Select(SimaticMlWriterTests.Fixture).ToList();
            foreach (var block in blocks)
            {
                Assert.True((await CallAsync<ImportBlockResult>("import_block", _fixture.Tools.ImportBlockAsync,
                    new ImportBlockInput { Platform = Platforms.Tia, ProjectPath = project, Block = block })).Imported, block.Name);
            }
            Assert.True((await CompileAsync(project)).Success);

            var different = new List<string>();
            foreach (var block in blocks)
            {
                var exported = await ExportAsync(project, block.Name, show: 200);
                // An initial value of zero or false is the default and is not kept (see ReadSymbols.IsDefault).
                foreach (var variable in block.Interface.Inputs.Concat(block.Interface.Outputs).Concat(block.Interface.Statics))
                {
                    variable.Initial = ReadSymbols.IsDefault(variable.Initial) ? null : variable.Initial;
                }
                var expected = ContractJson.Serialize(block);
                var actual = exported.Block == null ? "null" : ContractJson.Serialize(exported.Block);
                var converted = exported.Networks.Count(network => network.Status == NetworkStatus.Converted);
                _output.WriteLine($"{block.Name}: {converted}/{exported.Networks.Count} networks converted, equal to the imported block: {expected == actual}");
                foreach (var network in exported.Networks.Where(network => network.Status == NetworkStatus.Unsupported))
                {
                    _output.WriteLine($"  network {network.Index} unsupported: {network.Reason}");
                    _output.WriteLine("  " + network.Source);
                }
                if (expected != actual)
                {
                    different.Add(block.Name);
                    _output.WriteLine("  expected: " + expected);
                    _output.WriteLine("  actual:   " + actual);
                }
                Assert.Empty(exported.Errors);
            }
            Assert.Empty(different);
        }

        // Scenario 2: a block in SCL is returned unsupported with its text and without error.
        [Fact]
        public async Task C2ExportBlock_Scenario2_AnSclBlockIsUnsupportedWithItsText()
        {
            var project = await CreateProjectAsync("C2_Exportar_Scl");
            _fixture.Tools.Reader.GenerateBlocksFromSource(project, Path.Combine(
                TiaPlatformFixture.RepoRoot(), "servers", "tia", "PlcMcp.Tia.Tests", "Feasibility", "Escalar_FC.scl"));
            Assert.True((await CompileAsync(project)).Success);

            var exported = await ExportAsync(project, "Escalar_FC", show: 2000);

            Assert.Empty(exported.Errors);
            Assert.Equal((BlockKinds.Function, "SCL"), (exported.Kind, exported.Language));
            Assert.Null(exported.Block);
            var entry = Assert.Single(exported.Networks);
            Assert.Equal(NetworkStatus.Unsupported, entry.Status);
            Assert.Contains("IF #Crudo < 0 THEN", entry.Source);
            Assert.Contains("END_IF;", entry.Source);
        }

        // Scenario 3: the blocks of an existing project are exported from its copy; the original
        // and the list of blocks of the copy do not change.
        [Fact]
        public async Task C2ExportBlock_Scenario3_TheBlocksOfAnExistingProjectAreExportedFromItsCopy()
        {
            var source = Environment.GetEnvironmentVariable(TiaC2FeasibilityTests.HandmadeVariable);
            if (string.IsNullOrEmpty(source) || !File.Exists(source))
            {
                _output.WriteLine($"OMITTED: {TiaC2FeasibilityTests.HandmadeVariable} does not point to a project.");
                return;
            }
            var folder = Path.GetDirectoryName(source)!;
            var before = Hashes(folder);
            var opened = await CallAsync<OpenProjectCopyResult>("open_project_copy", _fixture.Tools.OpenProjectCopyAsync,
                new OpenProjectCopyInput { Platform = Platforms.Tia, SourcePath = source!, WorkDir = Path.Combine(_fixture.Work, "exportar-existente") });
            Assert.True(opened.Opened);
            var copy = opened.ProjectPath!;
            Assert.True((await CompileAsync(copy)).Success);

            var converted = 0;
            var unsupported = 0;
            var empty = 0;
            foreach (var block in opened.Blocks.Where(block => block.Kind != BlockKinds.DataBlock))
            {
                var exported = await ExportAsync(copy, block.Name, show: 4000);
                Assert.Empty(exported.Errors);
                converted += exported.Networks.Count(network => network.Status == NetworkStatus.Converted);
                unsupported += exported.Networks.Count(network => network.Status == NetworkStatus.Unsupported);
                empty += exported.Networks.Count(network => network.Status == NetworkStatus.Empty);
            }
            _output.WriteLine($"existing project: {converted} networks converted, {unsupported} unsupported, {empty} empty");

            var listed = await CallAsync<ListBlocksResult>("list_blocks", _fixture.Tools.ListBlocksAsync, new ListBlocksInput { Platform = Platforms.Tia, ProjectPath = copy });
            Assert.Equal(opened.Blocks.Select(block => block.Name), listed.Blocks.Select(block => block.Name));
            Assert.Equal(before, Hashes(folder));
            Assert.True(converted + unsupported > 0);
        }

        // Scenario 4 and the project that does not compile.
        [Fact]
        public async Task C2ExportBlock_Scenario4_AMissingBlockAndABlockThatDoesNotCompileAreStructuredErrors()
        {
            var project = await CreateProjectAsync("C2_Exportar_Errores");
            Assert.True((await CompileAsync(project)).Success);

            var missing = await ExportAsync(project, "No_Existe");
            Assert.Contains("Main", Assert.Single(missing.Errors).Message);
            Assert.Null(missing.Kind);

            _fixture.Tools.Blocks.ImportBlock(project, Path.Combine(
                TiaPlatformFixture.RepoRoot(), "servers", "tia", "PlcMcp.Tia.Tests", "Feasibility", "Motor_FB_error.xml"));
            Assert.False((await CompileAsync(project)).Success);
            var broken = await ExportAsync(project, "Motor_FB");
            Assert.Contains("no compila", Assert.Single(broken.Errors).Message);
            // The other blocks of the same project are still exported.
            var main = await ExportAsync(project, "Main");
            Assert.Empty(main.Errors);
        }
    }
}
