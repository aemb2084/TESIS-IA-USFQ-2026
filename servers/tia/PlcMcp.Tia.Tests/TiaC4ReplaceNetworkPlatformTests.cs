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
    /// TESIS-TASK-C4-REEMPLAZAR-RED, platform: replace_network of mcp-tia with TIA Portal V20. Run by hand:
    /// <c>dotnet test servers/tia/PlcMcp.Tia.Tests -p:VSTestTestCaseFilter="FullyQualifiedName~C4ReplaceNetwork"</c>.
    /// </summary>
    [Trait("Category", "Platform")]
    public class TiaC4ReplaceNetworkPlatformTests
    {
        private readonly ITestOutputHelper _output;
        private readonly string _work = Path.Combine(
            TiaPlatformFixture.RepoRoot(), "eval", "work", "platform", "tia-red-" + DateTime.Now.ToString("yyyyMMdd-HHmmss"));

        public TiaC4ReplaceNetworkPlatformTests(ITestOutputHelper output)
        {
            _output = output;
            Directory.CreateDirectory(_work);
            if (string.IsNullOrEmpty(Environment.GetEnvironmentVariable(TiaProjectCreator.PasswordVariable)))
            {
                // A throwaway password for projects that only these tests use; it is never written.
                Environment.SetEnvironmentVariable(TiaProjectCreator.PasswordVariable, "Tp." + Guid.NewGuid().ToString("N").Substring(0, 8) + "Zq7");
            }
        }

        private async Task<TResult> CallAsync<TResult>(string tool, Func<JsonElement, Task<string>> call, object input, int show = 400)
        {
            using (var arguments = JsonDocument.Parse(ContractJson.Serialize(input)))
            {
                var json = await call(arguments.RootElement);
                _output.WriteLine($"{tool} -> {(json.Length > show ? json.Substring(0, show) + "…" : json)}");
                return ContractJson.Deserialize<TResult>(json);
            }
        }

        private async Task<string> CreateAsync(TiaTools tools, string name, string folder)
        {
            var input = ContractJson.Deserialize<CreateProjectInput>(File.ReadAllText(Path.Combine(
                TiaPlatformFixture.RepoRoot(), "schemas", "fixtures", "create_project.input", "valid", "tia.json")));
            input.ProjectModel.ProjectName = name;
            input.WorkDir = Path.Combine(_work, folder);
            return (await CallAsync<CreateProjectResult>("create_project", tools.CreateProjectAsync, input)).ProjectPath!;
        }

        private Task<CompileProjectResult> CompileAsync(TiaTools tools, string project) => CallAsync<CompileProjectResult>(
            "compile_project", tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = project }, 1200);

        private Task<ExportBlockResult> ExportAsync(TiaTools tools, string project, string block) => CallAsync<ExportBlockResult>(
            "export_block", tools.ExportBlockAsync, new ExportBlockInput { Platform = Platforms.Tia, ProjectPath = project, BlockName = block }, 160);

        private Task<ReplaceNetworkResult> ReplaceAsync(TiaTools tools, string project, string block, int index, LadderNetwork network) =>
            CallAsync<ReplaceNetworkResult>("replace_network", tools.ReplaceNetworkAsync,
                new ReplaceNetworkInput { Platform = Platforms.Tia, ProjectPath = project, BlockName = block, Index = index, Network = network }, 900);

        private string CallSource(TiaTools tools, string project)
        {
            var file = Path.Combine(_work, "main-" + Guid.NewGuid().ToString("N") + ".xml");
            tools.Blocks.ExportBlock(project, "Main", file);
            return XDocument.Load(file).Descendants("SW.Blocks.CompileUnit").Last().Element("AttributeList")!.ToString();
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

        private static LadderNetwork Delay()
        {
            var network = new LadderNetwork { Title = "Retardo de 8 s" };
            network.Conditions.Add(new LadderCondition { Instruction = LadderInstructions.NormallyOpen, Operand = "Enclavado" });
            network.Conditions.Add(new LadderCondition { Instruction = LadderInstructions.NormallyClosed, Operand = "Paro" });
            network.Outputs.Add(new LadderOutput { Instruction = LadderInstructions.Ton, Instance = "Retardo", PresetMs = 8000 });
            return network;
        }

        private static LadderNetwork TagLogic()
        {
            var network = new LadderNetwork { Title = "Permiso" };
            network.Conditions.Add(new LadderCondition { Instruction = LadderInstructions.NormallyClosed, Operand = "DI_001" });
            network.Outputs.Add(new LadderOutput { Instruction = LadderInstructions.Coil, Operand = "DO_000" });
            return network;
        }

        // Scenarios 1, 2 and 4 on one project: an FB of three networks called from Main.
        [Fact]
        public async Task C4ReplaceNetwork_Scenario1_2_4_OnlyTheNetworkAskedForChangesInTiaPortal()
        {
            using (var tools = TiaTools.CreateDefault(line => Console.Error.WriteLine(line)))
            {
                var project = await CreateAsync(tools, "C4_Reemplazar_Red", "proyecto");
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

                // Scenario 1: the second network of the function block.
                var before = await ExportAsync(tools, project, block.Name);
                var replaced = await ReplaceAsync(tools, project, block.Name, 2, Delay());
                Assert.Empty(replaced.Errors);
                Assert.True(replaced.Replaced);
                Assert.True((await CompileAsync(tools, project)).Success);
                var after = await ExportAsync(tools, project, block.Name);
                Assert.Equal(3, after.Networks.Count);
                Assert.Equal(ContractJson.Serialize(before.Networks[0]), ContractJson.Serialize(after.Networks[0]));
                Assert.Equal(ContractJson.Serialize(before.Networks[2]), ContractJson.Serialize(after.Networks[2]));
                Assert.Equal(ContractJson.Serialize(Delay()), ContractJson.Serialize(after.Networks[1].Network));
                _output.WriteLine("FB: network 2 replaced, networks 1 and 3 equal, project compiles");

                // Scenario 2: Main has a network without logic and the call (outside the model).
                var main = await ExportAsync(tools, project, "Main");
                _output.WriteLine("Main before: " + string.Join(", ", main.Networks.Select(network => $"{network.Index}={network.Status}")));
                var callBefore = CallSource(tools, project);
                var inMain = await ReplaceAsync(tools, project, "Main", 1, TagLogic());
                Assert.Empty(inMain.Errors);
                Assert.True((await CompileAsync(tools, project)).Success);
                Assert.Equal(callBefore, CallSource(tools, project));
                var mainAfter = await ExportAsync(tools, project, "Main");
                _output.WriteLine("Main after: " + string.Join(", ", mainAfter.Networks.Select(network => $"{network.Index}={network.Status}")));
                Assert.Equal(ContractJson.Serialize(TagLogic()), ContractJson.Serialize(mainAfter.Networks[0].Network));
                Assert.Equal(NetworkStatus.Unsupported, mainAfter.Networks[1].Status);

                // Scenario 4: an index that does not exist changes nothing.
                var missing = await ReplaceAsync(tools, project, block.Name, 9, Delay());
                Assert.False(missing.Replaced);
                Assert.Contains("1, 2, 3", Assert.Single(missing.Errors).Message);
                var untouched = await ExportAsync(tools, project, block.Name);
                Assert.Equal(ContractJson.Serialize(after.Networks), ContractJson.Serialize(untouched.Networks));
            }
        }

        // Scenario 3: on the copy of an existing project the original keeps hash and date.
        [Fact]
        public async Task C4ReplaceNetwork_Scenario3_TheOriginalOfAnExistingProjectKeepsHashAndDate()
        {
            string source;
            var block = SimaticMlWriterTests.Fixture("temporizador");
            using (var owner = TiaTools.CreateDefault(line => Console.Error.WriteLine(line)))
            {
                source = await CreateAsync(owner, "Planta_Existente", "planta");
                Assert.True((await CallAsync<ImportBlockResult>("import_block", owner.ImportBlockAsync,
                    new ImportBlockInput { Platform = Platforms.Tia, ProjectPath = source, Block = block })).Imported);
                Assert.True((await CompileAsync(owner, source)).Success);
            }
            var folder = Path.GetDirectoryName(source)!;
            var before = Hashes(folder);

            using (var tools = TiaTools.CreateDefault(line => Console.Error.WriteLine(line)))
            {
                var opened = await CallAsync<OpenProjectCopyResult>("open_project_copy", tools.OpenProjectCopyAsync,
                    new OpenProjectCopyInput { Platform = Platforms.Tia, SourcePath = source, WorkDir = Path.Combine(_work, "trabajo") });
                Assert.True(opened.Opened);
                var copy = opened.ProjectPath!;
                Assert.True((await CompileAsync(tools, copy)).Success);

                var replaced = await ReplaceAsync(tools, copy, block.Name, 2, Delay());
                Assert.Empty(replaced.Errors);
                Assert.True((await CompileAsync(tools, copy)).Success);
                var after = await ExportAsync(tools, copy, block.Name);
                Assert.Equal(ContractJson.Serialize(Delay()), ContractJson.Serialize(after.Networks[1].Network));
            }
            Assert.Equal(before, Hashes(folder));
            _output.WriteLine($"original: {before.Count} files with the same hash and date");
        }
    }
}
