using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Threading.Tasks;
using PlcMcp.Common.Contract;
using Xunit;
using Xunit.Abstractions;

namespace PlcMcp.Tia.Tests
{
    /// <summary>
    /// TESIS-TASK-C5-TRADUCTORES, platform: TIA Portal V20 imports the SimaticML of every valid
    /// <c>ladder_block</c> fixture and the project compiles. Run by hand:
    /// <c>dotnet test servers/tia/PlcMcp.Tia.Tests -p:VSTestTestCaseFilter="FullyQualifiedName~C5Translator"</c>.
    /// </summary>
    [Trait("Category", "Platform")]
    public class TiaC5TranslatorPlatformTests : IClassFixture<TiaPlatformFixture>
    {
        private readonly TiaPlatformFixture _fixture;
        private readonly ITestOutputHelper _output;

        public TiaC5TranslatorPlatformTests(TiaPlatformFixture fixture, ITestOutputHelper output)
        {
            _fixture = fixture;
            _output = output;
        }

        [Fact]
        public async Task C5Translator_EveryValidFixtureIsImportedAndCompilesInTiaPortal()
        {
            var input = ContractJson.Deserialize<CreateProjectInput>(File.ReadAllText(Path.Combine(
                TiaPlatformFixture.RepoRoot(), "schemas", "fixtures", "create_project.input", "valid", "tia.json")));
            input.ProjectModel.ProjectName = "C5_Traductor";
            input.WorkDir = _fixture.Work;
            string project;
            using (var arguments = JsonDocument.Parse(ContractJson.Serialize(input)))
            {
                var created = ContractJson.Deserialize<CreateProjectResult>(await _fixture.Tools.CreateProjectAsync(arguments.RootElement));
                Assert.Empty(created.Errors);
                project = created.ProjectPath!;
            }

            var writer = new SimaticMlWriter();
            var failures = new List<string>();
            var fixtures = Directory.GetFiles(
                Path.Combine(TiaPlatformFixture.RepoRoot(), "schemas", "fixtures", "ladder_block", "valid"), "*.json")
                .OrderBy(file => file, StringComparer.Ordinal).ToList();
            foreach (var file in fixtures)
            {
                var name = Path.GetFileNameWithoutExtension(file);
                var written = writer.Write(ContractJson.Deserialize<LadderBlock>(File.ReadAllText(file)));
                Assert.Empty(written.Errors);
                var xml = Path.Combine(_fixture.Work, "c5-traductor-" + name + ".xml");
                File.WriteAllText(xml, written.Text);
                try
                {
                    _fixture.Tools.Blocks.ImportBlock(project, xml);
                    _output.WriteLine($"import {name} -> ok");
                }
                catch (Exception error)
                {
                    failures.Add($"import {name}: {error.Message}");
                    _output.WriteLine($"import {name} -> {error.GetType().Name}: {error.Message}");
                }
            }

            foreach (var line in _fixture.Tools.Blocks.CompileTree(project))
            {
                _output.WriteLine("compiler | " + line);
                if (line.Contains("| Error |") && !line.Contains("path=''"))
                {
                    failures.Add(line);
                }
            }
            var blocks = _fixture.Tools.Blocks.ListBlocks(project);
            _output.WriteLine("blocks: " + string.Join(", ", blocks.Select(block => block.ToString())));

            Assert.Empty(failures);
            Assert.Equal(fixtures.Count, blocks.Count(block => block.Kind == "FB"));
        }
    }
}
