using System;
using System.IO;
using System.Linq;
using System.Text.Json;
using System.Threading.Tasks;
using PlcMcp.Common.Contract;
using Xunit;
using Xunit.Abstractions;

namespace PlcMcp.Tia.Tests
{
    /// <summary>One TIA Portal session for every platform test of this assembly.</summary>
    public sealed class TiaPlatformFixture : IDisposable
    {
        public TiaPlatformFixture()
        {
            Work = Path.Combine(RepoRoot(), "eval", "work", "platform", "tia-" + DateTime.Now.ToString("yyyyMMdd-HHmmss"));
            Directory.CreateDirectory(Work);
            if (string.IsNullOrEmpty(Environment.GetEnvironmentVariable(TiaProjectCreator.PasswordVariable)))
            {
                // A throwaway password for projects that only these tests use; it is never written.
                Environment.SetEnvironmentVariable(TiaProjectCreator.PasswordVariable, "Tp." + Guid.NewGuid().ToString("N").Substring(0, 8) + "Zq7");
            }
            Tools = TiaTools.CreateDefault(line => Console.Error.WriteLine(line));
        }

        public string Work { get; }

        public TiaTools Tools { get; }

        public void Dispose() => Tools.Dispose();

        public static string RepoRoot()
        {
            var folder = new DirectoryInfo(AppDomain.CurrentDomain.BaseDirectory);
            while (folder != null && !File.Exists(Path.Combine(folder.FullName, "PlcMcp.slnx")))
            {
                folder = folder.Parent;
            }
            return folder?.FullName ?? throw new InvalidOperationException("PlcMcp.slnx not found");
        }
    }

    /// <summary>
    /// TESIS-TASK-C1-CREAR-PROYECTO, platform: needs TIA Portal V20 with Openness. Run by hand:
    /// <c>dotnet test PlcMcp.slnx -p:VSTestTestCaseFilter="Category=Platform"</c>.
    /// </summary>
    [Trait("Category", "Platform")]
    public class TiaPlatformTests : IClassFixture<TiaPlatformFixture>
    {
        private readonly TiaPlatformFixture _fixture;
        private readonly ITestOutputHelper _output;

        public TiaPlatformTests(TiaPlatformFixture fixture, ITestOutputHelper output)
        {
            _fixture = fixture;
            _output = output;
        }

        private async Task<CreateProjectResult> CreateAsync(CreateProjectInput input)
        {
            input.WorkDir = _fixture.Work;
            using (var arguments = JsonDocument.Parse(ContractJson.Serialize(input)))
            {
                var json = await _fixture.Tools.CreateProjectAsync(arguments.RootElement);
                _output.WriteLine("create_project -> " + json);
                Assert.DoesNotContain(Environment.GetEnvironmentVariable(TiaProjectCreator.PasswordVariable)!, json);
                return ContractJson.Deserialize<CreateProjectResult>(json);
            }
        }

        private static CreateProjectInput FixtureInput() =>
            ContractJson.Deserialize<CreateProjectInput>(File.ReadAllText(Path.Combine(
                TiaPlatformFixture.RepoRoot(), "schemas", "fixtures", "create_project.input", "valid", "tia.json")));

        [Fact]
        public async Task Scenario1_TheFixtureProjectIsCreatedInTiaPortal()
        {
            var result = await CreateAsync(FixtureInput());

            Assert.Empty(result.Errors);
            Assert.Empty(result.NotCreated);
            Assert.True(File.Exists(result.ProjectPath), result.ProjectPath);
            Assert.EndsWith(".ap20", result.ProjectPath);
            Assert.Contains("controller:6ES7 511-1AK02-0AB0", result.Created);
            Assert.Contains("module:2:6ES7 521-1BH00-0AB0", result.Created);
            Assert.Contains("module:3:6ES7 522-1BH01-0AB0", result.Created);
            Assert.Contains("protection:cpu", result.Created);
            Assert.Contains("tags:3", result.Created);

            // Scenario 3: the same request again does not overwrite the project.
            var stamp = File.GetLastWriteTimeUtc(result.ProjectPath!);
            var again = await CreateAsync(FixtureInput());
            Assert.Null(again.ProjectPath);
            Assert.Contains("no se sobrescribe", Assert.Single(again.Errors).Message);
            Assert.Equal(stamp, File.GetLastWriteTimeUtc(result.ProjectPath!));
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

        // TESIS-TASK-C3-COMPILAR, scenario 1: the project create_project made compiles.
        [Fact]
        public async Task Compile_Scenario1_TheCreatedProjectCompilesWithoutErrors()
        {
            var input = FixtureInput();
            input.ProjectModel.ProjectName = "Compila_01";
            var created = await CreateAsync(input);
            Assert.Empty(created.Errors);

            var compiled = await CompileAsync(created.ProjectPath!);

            Assert.True(compiled.Success);
            Assert.Empty(compiled.Errors);
            Assert.True(compiled.ElapsedS > 0);
        }

        private static CreateProjectInput FixtureInput(string fixture) =>
            ContractJson.Deserialize<CreateProjectInput>(File.ReadAllText(Path.Combine(
                TiaPlatformFixture.RepoRoot(), "schemas", "fixtures", "create_project.input", "valid", fixture + ".json")));

        /// <summary>Creates a project with another value of the CPU password (null for none).</summary>
        private async Task<CreateProjectResult> CreateWithPasswordAsync(CreateProjectInput input, string? password)
        {
            var original = Environment.GetEnvironmentVariable(TiaProjectCreator.PasswordVariable);
            try
            {
                Environment.SetEnvironmentVariable(TiaProjectCreator.PasswordVariable, password);
                input.WorkDir = _fixture.Work;
                using (var arguments = JsonDocument.Parse(ContractJson.Serialize(input)))
                {
                    var json = await _fixture.Tools.CreateProjectAsync(arguments.RootElement);
                    _output.WriteLine("create_project -> " + json);
                    if (!string.IsNullOrEmpty(password))
                    {
                        Assert.DoesNotContain(password!, json);
                    }
                    return ContractJson.Deserialize<CreateProjectResult>(json);
                }
            }
            finally
            {
                Environment.SetEnvironmentVariable(TiaProjectCreator.PasswordVariable, original);
            }
        }

        // TESIS-TASK-C1-S7-1200-PROTECCION, scenario 1 on the real compiler: without a password
        // the project is created without CPU protection and compiles. (Before this task the
        // project kept the default protection of TIA Portal and did not compile.)
        [Theory]
        [InlineData("tia", "Sin_Proteccion")]
        [InlineData("tia_s7_1200", "Sin_Proteccion_1200")]
        public async Task Protection_Scenario1_WithoutThePasswordTheProjectHasNoProtectionAndCompiles(string fixture, string name)
        {
            var input = FixtureInput(fixture);
            input.ProjectModel.ProjectName = name;

            var created = await CreateWithPasswordAsync(input, null);

            Assert.Empty(created.Errors);
            Assert.DoesNotContain("protection:cpu", created.Created);
            Assert.Equal("protection:cpu", Assert.Single(created.NotCreated).Item);
            Assert.Null(created.NotCreated[0].OriginalMessage);

            var compiled = await CompileAsync(created.ProjectPath!);

            Assert.True(compiled.Success);
            Assert.Empty(compiled.Errors);
            // What the compiler still says about the missing protection is a warning, structured.
            Assert.All(compiled.Warnings, warning => Assert.Equal(PlcErrorKind.Protection, warning.Kind));
        }

        // Scenario 2: a password TIA Portal rejects (its policy asks for more than letters) does
        // not leave a project that cannot compile: the protection is removed and it is reported.
        [Fact]
        public async Task Protection_Scenario2_ARejectedPasswordLeavesTheProjectWithoutProtectionAndItCompiles()
        {
            var input = FixtureInput();
            input.ProjectModel.ProjectName = "Clave_Rechazada";

            var created = await CreateWithPasswordAsync(input, "sololetras");

            Assert.Empty(created.Errors);
            var item = Assert.Single(created.NotCreated);
            Assert.Equal("protection:cpu", item.Item);
            Assert.NotNull(item.OriginalMessage);
            Assert.Contains("sin protección", item.ManualInstruction);

            var compiled = await CompileAsync(created.ProjectPath!);

            Assert.True(compiled.Success);
            Assert.Empty(compiled.Errors);
        }

        // TESIS-TASK-C1-S7-1200-PROTECCION, S7-1200: the project of the fixture (CPU 1214C and
        // four signal modules) is created with its tags, protected with the password and compiles.
        [Fact]
        public async Task S71200_TheFixtureProjectIsCreatedWithItsProtectionAndCompiles()
        {
            var created = await CreateAsync(FixtureInput("tia_s7_1200"));

            Assert.Empty(created.Errors);
            Assert.Empty(created.NotCreated);
            Assert.Contains("controller:6ES7 214-1AG40-0XB0", created.Created);
            Assert.Contains("module:2:6ES7 221-1BH32-0XB0", created.Created);
            Assert.Contains("module:3:6ES7 222-1BH32-0XB0", created.Created);
            Assert.Contains("module:4:6ES7 231-4HD32-0XB0", created.Created);
            Assert.Contains("module:5:6ES7 232-4HD32-0XB0", created.Created);
            Assert.Contains("ip:192.168.1.10", created.Created);
            Assert.Contains("protection:cpu", created.Created);
            Assert.Contains("tags:7", created.Created);

            var compiled = await CompileAsync(created.ProjectPath!);

            Assert.True(compiled.Success);
            Assert.Empty(compiled.Errors);
        }

        // Candidates for the curated table: the six signal modules of the S7-1200 in slots 2 to
        // 7; the signal modules go one after another (a gap does not compile), the last slot is
        // 9 and slot 10 does not exist.
        [Fact]
        public async Task Measurement_SignalModulesOfTheS71200AndItsSlots()
        {
            var input = FixtureInput("tia_s7_1200");
            var model = input.ProjectModel;
            model.ProjectName = "Medicion_S7_1200";
            model.Modules.Add(new ModuleSpec { Slot = 6, CatalogRef = "6ES7 231-4HF32-0XB0", Kind = "AI", Channels = 8, Firmware = "V2.1" });
            model.Modules.Add(new ModuleSpec { Slot = 7, CatalogRef = "6ES7 232-4HB32-0XB0", Kind = "AO", Channels = 2, Firmware = "V2.1" });
            model.Modules.Add(new ModuleSpec { Slot = 8, CatalogRef = "6ES7 222-1BH32-0XB0", Kind = "DO", Channels = 16, Firmware = "V2.0" });
            model.Modules.Add(new ModuleSpec { Slot = 9, CatalogRef = "6ES7 221-1BH32-0XB0", Kind = "DI", Channels = 16, Firmware = "V2.0" });
            model.Modules.Add(new ModuleSpec { Slot = 10, CatalogRef = "6ES7 221-1BH32-0XB0", Kind = "DI", Channels = 16, Firmware = "V2.0" });
            model.Tags.Add(new TagSpec { Name = "AI_107", Kind = "AI", Slot = 6, Channel = 7 });
            model.Tags.Add(new TagSpec { Name = "AO_101", Kind = "AO", Slot = 7, Channel = 1 });
            model.Tags.Add(new TagSpec { Name = "DI_915", Kind = "DI", Slot = 9, Channel = 15 });

            var created = await CreateAsync(input);

            Assert.Empty(created.Errors);
            Assert.Contains("module:6:6ES7 231-4HF32-0XB0", created.Created);
            Assert.Contains("module:7:6ES7 232-4HB32-0XB0", created.Created);
            Assert.Contains("module:8:6ES7 222-1BH32-0XB0", created.Created);
            Assert.Contains("module:9:6ES7 221-1BH32-0XB0", created.Created);
            Assert.Contains("tags:10", created.Created);
            Assert.Equal("module:10:6ES7 221-1BH32-0XB0", Assert.Single(created.NotCreated).Item);

            var compiled = await CompileAsync(created.ProjectPath!);

            Assert.True(compiled.Success);
            Assert.Empty(compiled.Errors);
        }

        [Fact]
        public async Task Measurement_AnalogModulesOfTheS71500ExistInTheInstalledCatalog()
        {
            // Candidates for the curated table (servers/dominio/data/hardware.json): they enter
            // only if this run creates them and their tags.
            var input = FixtureInput();
            var model = input.ProjectModel;
            model.ProjectName = "Medicion_Analogicas";
            model.Modules.Add(new ModuleSpec { Slot = 4, CatalogRef = "6ES7 531-7KF00-0AB0", Kind = "AI", Channels = 8 });
            model.Modules.Add(new ModuleSpec { Slot = 5, CatalogRef = "6ES7 532-5HD00-0AB0", Kind = "AO", Channels = 4 });
            model.Tags.Add(new TagSpec { Name = "AI_000", Kind = "AI", Slot = 4, Channel = 0 });
            model.Tags.Add(new TagSpec { Name = "AI_007", Kind = "AI", Slot = 4, Channel = 7 });
            model.Tags.Add(new TagSpec { Name = "AO_000", Kind = "AO", Slot = 5, Channel = 0 });
            model.Tags.Add(new TagSpec { Name = "AO_003", Kind = "AO", Slot = 5, Channel = 3 });

            var result = await CreateAsync(input);

            Assert.Empty(result.Errors);
            Assert.Empty(result.NotCreated);
            Assert.Contains("module:4:6ES7 531-7KF00-0AB0", result.Created);
            Assert.Contains("module:5:6ES7 532-5HD00-0AB0", result.Created);
            Assert.Contains("tags:7", result.Created);
        }

        [Fact]
        public async Task Scenario2_AnArticleThatIsNotInTheCatalogIsReportedAndTheRestIsCreated()
        {
            var input = FixtureInput();
            input.ProjectModel.ProjectName = "Modulo_Desconocido";
            input.ProjectModel.Modules.Add(new ModuleSpec { Slot = 4, CatalogRef = "6ES7 999-9XX99-9XX9", Kind = "DI", Channels = 16 });

            var result = await CreateAsync(input);

            Assert.Empty(result.Errors);
            Assert.True(File.Exists(result.ProjectPath));
            Assert.Contains("module:2:6ES7 521-1BH00-0AB0", result.Created);
            Assert.Equal("module:4:6ES7 999-9XX99-9XX9", result.NotCreated.Single().Item);
        }
    }
}
