using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text.Json;
using System.Threading.Tasks;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using Xunit;
using Xunit.Abstractions;

namespace PlcMcp.Tia.Tests
{
    /// <summary>
    /// TESIS-TASK-C2-LEER-ESTRUCTURA, platform: read_project of mcp-tia with TIA Portal V20. The
    /// existing project is the one of <c>PLC_C2_TIA_PROJECT</c>, read through a copy. Run by hand:
    /// <c>dotnet test servers/tia/PlcMcp.Tia.Tests -p:VSTestTestCaseFilter="FullyQualifiedName~C2ReadProject"</c>.
    /// </summary>
    [Trait("Category", "Platform")]
    public class TiaC2ReadProjectPlatformTests : IClassFixture<TiaPlatformFixture>
    {
        private readonly TiaPlatformFixture _fixture;
        private readonly ITestOutputHelper _output;

        public TiaC2ReadProjectPlatformTests(TiaPlatformFixture fixture, ITestOutputHelper output)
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

        private Task<ReadProjectResult> ReadAsync(string project) => CallAsync<ReadProjectResult>(
            "read_project", _fixture.Tools.ReadProjectAsync, new ReadProjectInput { Platform = Platforms.Tia, ProjectPath = project });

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

        // Scenarios 1 and 2: what create_project and import_block wrote is what read_project reads.
        [Fact]
        public async Task C2ReadProject_Scenario1_2_ACreatedProjectIsReadBackWithTheInterfaceOfItsBlock()
        {
            var input = ContractJson.Deserialize<CreateProjectInput>(File.ReadAllText(Path.Combine(
                TiaPlatformFixture.RepoRoot(), "schemas", "fixtures", "create_project.input", "valid", "tia.json")));
            var model = input.ProjectModel;
            model.ProjectName = "C2_Leer";
            input.WorkDir = _fixture.Work;
            var project = (await CallAsync<CreateProjectResult>("create_project", _fixture.Tools.CreateProjectAsync, input)).ProjectPath!;
            var block = SimaticMlWriterTests.Fixture("temporizador");
            Assert.True((await CallAsync<ImportBlockResult>("import_block", _fixture.Tools.ImportBlockAsync,
                new ImportBlockInput { Platform = Platforms.Tia, ProjectPath = project, Block = block })).Imported);
            Assert.True((await CallAsync<CompileProjectResult>("compile_project", _fixture.Tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = project })).Success);

            var read = await ReadAsync(project);

            Assert.Empty(read.Errors);
            Assert.Equal(model.Controller.CatalogRef, read.Controller!.CatalogRef);
            Assert.Equal(model.Controller.Firmware, read.Controller.Firmware);
            Assert.Equal(model.Controller.Ip, read.Controller.Ip);
            Assert.Equal(model.Modules.Select(module => (module.Slot, module.CatalogRef)), read.Modules.Select(module => (module.Slot, module.CatalogRef)));
            Assert.Equal(model.Tags.Select(tag => tag.Name), read.Tags.Select(tag => tag.Name));
            Assert.All(read.Tags, tag => Assert.StartsWith("%", tag.Address));
            var readBlock = read.Blocks.Single(candidate => candidate.Name == block.Name);
            Assert.Equal(BlockKinds.FunctionBlock, readBlock.Kind);
            Assert.Equal(block.Interface.Inputs.Select(variable => variable.Name), readBlock.Interface!.Inputs.Select(variable => variable.Name));
            Assert.Equal(block.Interface.Outputs.Select(variable => variable.Name), readBlock.Interface.Outputs.Select(variable => variable.Name));
            Assert.Equal(block.Interface.Statics.Select(variable => variable.Name), readBlock.Interface.Statics.Select(variable => variable.Name));
            Assert.Contains(read.Blocks, candidate => candidate.Name == "Main" && candidate.Kind == BlockKinds.Program);
        }

        // Scenario 3: an existing project is read through its copy and the original is untouched.
        [Fact]
        public async Task C2ReadProject_Scenario3_AnExistingProjectIsReadFromItsCopy()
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
                new OpenProjectCopyInput { Platform = Platforms.Tia, SourcePath = source!, WorkDir = Path.Combine(_fixture.Work, "leer-existente") });
            Assert.True(opened.Opened);

            var first = await ReadAsync(opened.ProjectPath!);
            Assert.True((await CallAsync<CompileProjectResult>("compile_project", _fixture.Tools.CompileProjectAsync, new CompileProjectInput { ProjectPath = opened.ProjectPath! })).Success);
            var read = await ReadAsync(opened.ProjectPath!);

            _output.WriteLine($"before compiling: {first.Blocks.Count(block => block.Note != null)} blocks without interface; after: {read.Blocks.Count(block => block.Note != null)}");
            Assert.Empty(read.Errors);
            Assert.Equal(opened.Controller, read.Controller!.CatalogRef);
            Assert.Equal(opened.Blocks.Select(block => block.Name).OrderBy(name => name), read.Blocks.Select(block => block.Name).OrderBy(name => name));
            Assert.Equal(before, Hashes(folder));
        }

        // Scenario 4: a path that does not exist and a file TIA Portal cannot open.
        [Fact]
        public async Task C2ReadProject_Scenario4_WhatCannotBeOpenedIsAStructuredError()
        {
            var missing = await ReadAsync(Path.Combine(_fixture.Work, "No_Existe", "No_Existe.ap20"));
            Assert.Contains("No_Existe", Assert.Single(missing.Errors).Message);
            Assert.Null(missing.Controller);

            var folder = Path.Combine(_fixture.Work, "Falso");
            Directory.CreateDirectory(folder);
            var fake = Path.Combine(folder, "Falso.ap20");
            File.WriteAllText(fake, "no es un proyecto");
            var broken = await ReadAsync(fake);
            var error = Assert.Single(broken.Errors);
            Assert.NotEmpty(error.OriginalMessage);
            Assert.Null(broken.Controller);
        }
    }
}
