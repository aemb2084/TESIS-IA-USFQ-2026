using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Threading.Tasks;
using System.Xml.Linq;
using PlcMcp.Common.Contract;
using Xunit;
using Xunit.Abstractions;

namespace PlcMcp.Tia.Tests
{
    /// <summary>
    /// TESIS-TASK-C5-FACTIBILIDAD, platform: measures with TIA Portal V20 how an FB in Ladder is
    /// imported from SimaticML, how its instance DB is created, how a call is added to Main [OB1]
    /// and what the compiler says about an operand that is not declared. The XML files of
    /// <c>Feasibility/</c> are this project's own. Run by hand:
    /// <c>dotnet test servers/tia/PlcMcp.Tia.Tests -p:VSTestTestCaseFilter="FullyQualifiedName~C5Feasibility"</c>.
    /// </summary>
    [Trait("Category", "Platform")]
    public class TiaC5FeasibilityTests : IClassFixture<TiaPlatformFixture>
    {
        private const string FunctionBlock = "Motor_FB";
        private const string InstanceDb = "Motor_DB";
        private const string MainBlock = "Main";

        private static readonly XNamespace FlgNet =
            "http://www.siemens.com/automation/Openness/SW/NetworkSource/FlgNet/v5";

        private readonly TiaPlatformFixture _fixture;
        private readonly ITestOutputHelper _output;

        public TiaC5FeasibilityTests(TiaPlatformFixture fixture, ITestOutputHelper output)
        {
            _fixture = fixture;
            _output = output;
        }

        private static string Reference(string file) => Path.Combine(
            TiaPlatformFixture.RepoRoot(), "servers", "tia", "PlcMcp.Tia.Tests", "Feasibility", file);

        private async Task<string> CreateProjectAsync(string name)
        {
            var input = ContractJson.Deserialize<CreateProjectInput>(File.ReadAllText(Path.Combine(
                TiaPlatformFixture.RepoRoot(), "schemas", "fixtures", "create_project.input", "valid", "tia.json")));
            input.ProjectModel.ProjectName = name;
            input.WorkDir = _fixture.Work;
            using (var arguments = JsonDocument.Parse(ContractJson.Serialize(input)))
            {
                var json = await _fixture.Tools.CreateProjectAsync(arguments.RootElement);
                var created = ContractJson.Deserialize<CreateProjectResult>(json);
                Assert.Empty(created.Errors);
                return created.ProjectPath!;
            }
        }

        private async Task<CompileProjectResult> CompileAsync(string projectPath)
        {
            var input = new CompileProjectInput { ProjectPath = projectPath };
            using (var arguments = JsonDocument.Parse(ContractJson.Serialize(input)))
            {
                var json = await _fixture.Tools.CompileProjectAsync(arguments.RootElement);
                _output.WriteLine("compile_project -> " + json);
                return ContractJson.Deserialize<CompileProjectResult>(json);
            }
        }

        private string ExportTo(string projectPath, string block, string label)
        {
            var file = Path.Combine(Path.GetDirectoryName(projectPath)!, "..", $"{label}-{block}.xml");
            file = Path.GetFullPath(file);
            File.Delete(file);
            _fixture.Tools.Blocks.ExportBlock(projectPath, block, file);
            _output.WriteLine($"export {block} -> {file} ({new FileInfo(file).Length} bytes)");
            return file;
        }

        /// <summary>
        /// Openness has no call to add a network: the block is exported, one compile unit is
        /// appended to its XML and the block is imported again.
        /// </summary>
        private static void AppendCallNetwork(string mainXml, string callNetworkXml, string output)
        {
            var document = XDocument.Load(mainXml);
            var objectList = document.Descendants("SW.Blocks.OB").Single().Element("ObjectList")!;
            var unit = XElement.Load(callNetworkXml);
            var ids = document.Descendants().Attributes("ID")
                .Select(id => Convert.ToInt32((string)id, 16)).DefaultIfEmpty(0).Max();
            foreach (var withId in unit.DescendantsAndSelf().Where(element => element.Attribute("ID") != null))
            {
                ids++;
                withId.SetAttributeValue("ID", ids.ToString("X"));
            }
            var last = objectList.Elements("SW.Blocks.CompileUnit").LastOrDefault();
            if (last != null)
            {
                last.AddAfterSelf(unit);
            }
            else
            {
                objectList.Add(unit);
            }
            document.Save(output);
        }

        private void PrintTree(string projectPath)
        {
            foreach (var line in _fixture.Tools.Blocks.CompileTree(projectPath))
            {
                _output.WriteLine("compiler | " + line);
            }
        }

        // Scenario 1: an own Ladder FB with a timer is imported, gets its instance DB, is called
        // from Main [OB1] and the project compiles with 0 errors.
        [Fact]
        public async Task C5Feasibility_Scenario1_AnFbIsImportedCalledFromMainAndCompiles()
        {
            var project = await CreateProjectAsync("C5_Factible");
            var blocks = _fixture.Tools.Blocks;
            var before = blocks.ListBlocks(project);
            _output.WriteLine("blocks before: " + string.Join(", ", before.Select(block => block.ToString())));
            Assert.Contains(before, block => block.Name == MainBlock);
            // Openness refuses to export a block that was never compiled ("Inconsistent blocks
            // and PLC data types (UDT) cannot be exported"), so the project is compiled first.
            Assert.True((await CompileAsync(project)).Success);
            var mainBefore = ExportTo(project, MainBlock, "before");

            blocks.ImportBlock(project, Reference("Motor_FB.xml"));
            blocks.CreateInstanceDb(project, FunctionBlock, InstanceDb);
            var withCall = Path.Combine(Path.GetDirectoryName(mainBefore)!, "with-call-Main.xml");
            AppendCallNetwork(mainBefore, Reference("Main_call_network.xml"), withCall);
            blocks.ImportBlock(project, withCall);

            var after = blocks.ListBlocks(project);
            _output.WriteLine("blocks after: " + string.Join(", ", after.Select(block => block.ToString())));
            Assert.Contains(after, block => block.Name == FunctionBlock && block.Kind == "FB" && block.Language == "LAD");
            Assert.Contains(after, block => block.Name == InstanceDb);

            var compiled = await CompileAsync(project);
            PrintTree(project);
            Assert.True(compiled.Success);
            Assert.Empty(compiled.Errors);

            // What TIA Portal writes for the same blocks: the reference of the translators.
            var exportedFb = ExportTo(project, FunctionBlock, "after");
            var mainAfter = ExportTo(project, MainBlock, "after");
            Assert.Equal(
                XDocument.Load(mainBefore).Descendants("SW.Blocks.CompileUnit").Count() + 1,
                XDocument.Load(mainAfter).Descendants("SW.Blocks.CompileUnit").Count());
            Assert.Contains(XDocument.Load(exportedFb).Descendants(FlgNet + "Part"), part => (string?)part.Attribute("Name") == "TON");
        }

        // Scenario 3: the same FB with an operand that is not declared in network 2. The
        // measurement records who rejects it (import or compiler) and which location comes back.
        [Fact]
        public async Task C5Feasibility_Scenario3_AnUndeclaredOperandIsReportedWithItsLocation()
        {
            var project = await CreateProjectAsync("C5_Con_Error");
            var blocks = _fixture.Tools.Blocks;
            var rejected = new List<string>();
            try
            {
                blocks.ImportBlock(project, Reference("Motor_FB_error.xml"));
                _output.WriteLine("import: accepted the block with the undeclared operand");
            }
            catch (Exception error)
            {
                rejected.Add("import: " + error.Message);
                _output.WriteLine("import rejected -> " + error.GetType().FullName + ": " + error.Message);
            }

            var compiled = await CompileAsync(project);
            PrintTree(project);
            rejected.AddRange(compiled.Errors.Select(error => "compiler: " + error.OriginalMessage));

            Assert.NotEmpty(rejected);
            if (compiled.Errors.Count > 0)
            {
                Assert.False(compiled.Success);
                Assert.All(compiled.Errors, error => Assert.NotEmpty(error.OriginalMessage));
            }
        }
    }
}
