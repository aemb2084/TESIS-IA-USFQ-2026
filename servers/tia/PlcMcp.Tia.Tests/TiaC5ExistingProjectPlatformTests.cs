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
    /// TESIS-TASK-C5-PROYECTO-EXISTENTE, platform: a block is added to an existing TIA Portal V20
    /// project through a copy. The "existing" project is this project's own: it is created here
    /// with previous logic, closed, and then treated as the engineer's. Run by hand:
    /// <c>dotnet test servers/tia/PlcMcp.Tia.Tests -p:VSTestTestCaseFilter="FullyQualifiedName~C5Existing"</c>.
    /// </summary>
    [Trait("Category", "Platform")]
    public class TiaC5ExistingProjectPlatformTests
    {
        private readonly ITestOutputHelper _output;
        private readonly string _work = Path.Combine(
            TiaPlatformFixture.RepoRoot(), "eval", "work", "platform", "tia-existente-" + DateTime.Now.ToString("yyyyMMdd-HHmmss"));

        public TiaC5ExistingProjectPlatformTests(ITestOutputHelper output)
        {
            _output = output;
            Directory.CreateDirectory(_work);
            if (string.IsNullOrEmpty(Environment.GetEnvironmentVariable(TiaProjectCreator.PasswordVariable)))
            {
                // A throwaway password for projects that only these tests use; it is never written.
                Environment.SetEnvironmentVariable(TiaProjectCreator.PasswordVariable, "Tp." + Guid.NewGuid().ToString("N").Substring(0, 8) + "Zq7");
            }
        }

        private async Task<TResult> CallAsync<TResult>(string tool, Func<JsonElement, Task<string>> call, object input)
        {
            using (var arguments = JsonDocument.Parse(ContractJson.Serialize(input)))
            {
                var json = await call(arguments.RootElement);
                _output.WriteLine($"{tool} -> {(json.Length > 700 ? json.Substring(0, 700) + "…" : json)}");
                return ContractJson.Deserialize<TResult>(json);
            }
        }

        private static AddBlockCallInput Call(string project, string block) => new AddBlockCallInput
        {
            Platform = Platforms.Tia,
            ProjectPath = project,
            TargetBlock = "Main",
            BlockName = block,
            InstanceName = block + "_01",
        };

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

        private List<string> Networks(TiaTools tools, string project, string block, string label)
        {
            var file = Path.Combine(_work, $"{label}-{block}.xml");
            File.Delete(file);
            tools.Blocks.ExportBlock(project, block, file);
            return XDocument.Load(file).Descendants("SW.Blocks.CompileUnit").Select(unit => unit.Element("AttributeList")!.ToString()).ToList();
        }

        // Scenarios 1 and 2: the original keeps its hashes and dates; in the copy only the new
        // block and one new network of Main appear.
        [Fact]
        public async Task C5Existing_Scenario1_2_TheOriginalIsUntouchedAndOnlyTheNewLogicChanges()
        {
            // The engineer's project: created here, with a block and its call, then closed.
            string source;
            using (var owner = TiaTools.CreateDefault(line => Console.Error.WriteLine(line)))
            {
                var input = ContractJson.Deserialize<CreateProjectInput>(File.ReadAllText(Path.Combine(
                    TiaPlatformFixture.RepoRoot(), "schemas", "fixtures", "create_project.input", "valid", "tia.json")));
                input.ProjectModel.ProjectName = "Planta_Existente";
                input.WorkDir = Path.Combine(_work, "planta");
                source = (await CallAsync<CreateProjectResult>("create_project", owner.CreateProjectAsync, input)).ProjectPath!;
                var previous = SimaticMlWriterTests.Fixture("arranque_paro");
                Assert.True((await CallAsync<ImportBlockResult>("import_block", owner.ImportBlockAsync,
                    new ImportBlockInput { Platform = Platforms.Tia, ProjectPath = source, Block = previous })).Imported);
                Assert.True((await CallAsync<CompileProjectResult>("compile_project", owner.CompileProjectAsync, new CompileProjectInput { ProjectPath = source })).Success);
                Assert.True((await CallAsync<AddBlockCallResult>("add_block_call", owner.AddBlockCallAsync, Call(source, previous.Name))).Added);
                Assert.True((await CallAsync<CompileProjectResult>("compile_project", owner.CompileProjectAsync, new CompileProjectInput { ProjectPath = source })).Success);

                // Scenario 4, measured: the project is still open in the TIA Portal that created it.
                var whileOpen = await CallAsync<OpenProjectCopyResult>("open_project_copy (project open)", owner.OpenProjectCopyAsync,
                    new OpenProjectCopyInput { Platform = Platforms.Tia, SourcePath = source, WorkDir = Path.Combine(_work, "abierto") });
                _output.WriteLine("with the project open in TIA Portal: opened=" + whileOpen.Opened + " "
                    + string.Join(" | ", whileOpen.Errors.Select(error => error.Message + " «" + error.OriginalMessage + "»")));
            }

            var folder = Path.GetDirectoryName(source)!;
            var before = Hashes(folder);

            using (var tools = TiaTools.CreateDefault(line => Console.Error.WriteLine(line)))
            {
                var opened = await CallAsync<OpenProjectCopyResult>("open_project_copy", tools.OpenProjectCopyAsync,
                    new OpenProjectCopyInput { Platform = Platforms.Tia, SourcePath = source, WorkDir = Path.Combine(_work, "trabajo") });
                Assert.Empty(opened.Errors);
                Assert.True(opened.Opened);
                var copy = opened.ProjectPath!;
                Assert.NotEqual(source, copy);
                Assert.StartsWith(Path.Combine(_work, "trabajo"), copy);
                Assert.Equal("6ES7 511-1AK02-0AB0", opened.Controller);
                Assert.Contains(opened.Blocks, block => block.Name == "Main" && block.Kind == BlockKinds.Program);
                Assert.Contains(opened.Blocks, block => block.Name == "Motor_Arranque_Paro" && block.Kind == BlockKinds.FunctionBlock);

                Assert.True((await CallAsync<CompileProjectResult>("compile_project", tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = copy })).Success);
                var mainBefore = Networks(tools, copy, "Main", "antes");
                var oldBlockBefore = Networks(tools, copy, "Motor_Arranque_Paro", "antes");

                var added = SimaticMlWriterTests.Fixture("temporizador");
                Assert.True((await CallAsync<ImportBlockResult>("import_block", tools.ImportBlockAsync,
                    new ImportBlockInput { Platform = Platforms.Tia, ProjectPath = copy, Block = added })).Imported);
                Assert.True((await CallAsync<CompileProjectResult>("compile_project", tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = copy })).Success);
                var call = await CallAsync<AddBlockCallResult>("add_block_call", tools.AddBlockCallAsync, Call(copy, added.Name));
                Assert.True(call.Added);
                var compiled = await CallAsync<CompileProjectResult>("compile_project", tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = copy });
                Assert.True(compiled.Success);

                // Scenario 2: nothing collateral.
                var mainAfter = Networks(tools, copy, "Main", "despues");
                Assert.Equal(mainBefore.Count + 1, mainAfter.Count);
                Assert.Equal(mainBefore, mainAfter.Take(mainBefore.Count));
                Assert.Equal(oldBlockBefore, Networks(tools, copy, "Motor_Arranque_Paro", "despues"));
                var listed = await CallAsync<ListBlocksResult>("list_blocks", tools.ListBlocksAsync, new ListBlocksInput { Platform = Platforms.Tia, ProjectPath = copy });
                Assert.Equal(
                    opened.Blocks.Select(block => block.Name).Concat(new[] { added.Name, added.Name + "_01" }).OrderBy(name => name),
                    listed.Blocks.Select(block => block.Name).OrderBy(name => name));
            }

            // Scenario 1: every file of the original keeps its hash and its date.
            var after = Hashes(folder);
            _output.WriteLine($"original: {before.Count} files before, {after.Count} after");
            Assert.Equal(before, after);
        }

        // Scenario 3: a project of another version is not copied and never reaches TIA Portal.
        [Fact]
        public async Task C5Existing_Scenario3_AProjectOfAnotherVersionIsRejectedWithTheInstruction()
        {
            var folder = Path.Combine(_work, "vieja", "Linea_Vieja");
            Directory.CreateDirectory(folder);
            var source = Path.Combine(folder, "Linea_Vieja.ap19");
            File.WriteAllText(source, "no es un proyecto real");
            using (var tools = TiaTools.CreateDefault(line => Console.Error.WriteLine(line)))
            {
                var result = await CallAsync<OpenProjectCopyResult>("open_project_copy", tools.OpenProjectCopyAsync,
                    new OpenProjectCopyInput { Platform = Platforms.Tia, SourcePath = source, WorkDir = Path.Combine(_work, "trabajo-vieja") });

                Assert.False(result.Opened);
                Assert.Null(result.ProjectPath);
                Assert.Contains("V20", Assert.Single(result.Errors).Message);
                Assert.False(Directory.Exists(Path.Combine(_work, "trabajo-vieja")));
            }
        }
    }
}
