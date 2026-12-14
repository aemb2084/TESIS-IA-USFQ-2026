using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security;
using System.Threading.Tasks;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Session;
using Xunit;

namespace PlcMcp.Tia.Tests
{
    /// <summary>
    /// TESIS-TASK-C1-CREAR-PROYECTO: create_project of mcp-tia against a simulated engine.
    /// </summary>
    public class TiaProjectCreatorTests : IDisposable
    {
        private const string Password = "S3creto.Unico-9041";
        private readonly string _work = Path.Combine(Path.GetTempPath(), "plcmcp-tia-" + Guid.NewGuid().ToString("N"));
        private readonly List<string> _log = new List<string>();

        public TiaProjectCreatorTests() => Directory.CreateDirectory(_work);

        public void Dispose() => Directory.Delete(_work, true);

        private sealed class FakeEngine : ITiaEngine
        {
            public List<string> Calls { get; } = new List<string>();

            public HashSet<string> MissingFromCatalog { get; } = new HashSet<string>();

            public HashSet<int> SlotsThatFail { get; } = new HashSet<int>();

            public bool OffersProtection { get; set; } = true;

            public int PasswordLength { get; private set; }

            public string CreateProject(string folder, string name)
            {
                Calls.Add($"CreateProject {name}");
                return Path.Combine(folder, name, name + ".ap20");
            }

            public void CreateStation(string typeIdentifier, string plcName, string stationName) =>
                Calls.Add($"CreateStation {typeIdentifier}");

            public string? ResolveType(string catalogRef) =>
                MissingFromCatalog.Contains(catalogRef) ? null : $"OrderNumber:{catalogRef}/V9.9";

            public void PlugModule(int slot, string typeIdentifier, string name)
            {
                if (SlotsThatFail.Contains(slot))
                {
                    throw new InvalidOperationException("The module cannot be plugged into this slot.");
                }
                Calls.Add($"PlugModule {slot} {typeIdentifier}");
            }

            public int StartAddress(int slot, bool output) => (slot - 2) * 2;

            public void ConnectIp(string subnetName, string ip) => Calls.Add($"ConnectIp {ip}");

            public string? ProtectFailure { get; set; }

            public string? UnprotectFailure { get; set; }

            public bool Unprotect()
            {
                if (UnprotectFailure != null)
                {
                    throw new InvalidOperationException(UnprotectFailure);
                }
                Calls.Add("Unprotect");
                return OffersProtection;
            }

            public bool Protect(SecureString password)
            {
                if (ProtectFailure != null)
                {
                    throw new InvalidOperationException(ProtectFailure);
                }
                PasswordLength = password.Length;
                Calls.Add("Protect");
                return OffersProtection;
            }

            public void CreateTagTable(string name) => Calls.Add($"CreateTagTable {name}");

            public void CreateTag(string table, string name, string dataType, string address) =>
                Calls.Add($"CreateTag {name} {dataType} {address}");

            public void Save() => Calls.Add("Save");
        }

        private TiaProjectCreator Creator(FakeEngine engine, string? password = Password, bool connects = true) =>
            new TiaProjectCreator(
                engine,
                () => Task.FromResult(new SessionOpenResult(connects, 1, connects ? "" : "No se pudo abrir la sesión con TIA Portal.")),
                name => name == "PLC_TIA_CPU_PASSWORD" ? password : null,
                _log.Add);

        private CreateProjectInput Input() =>
            new CreateProjectInput { ProjectModel = TiaPlanTests.Model(), WorkDir = _work };

        [Fact]
        public async Task Scenario1_TheProjectIsCreatedWithItsCpuModulesIpAndTags()
        {
            var engine = new FakeEngine();

            var result = await Creator(engine).CreateAsync(Input());

            Assert.Empty(result.Errors);
            Assert.Empty(result.NotCreated);
            Assert.Equal(Path.Combine(_work, "Mezcladora_01", "Mezcladora_01.ap20"), result.ProjectPath);
            Assert.Equal(
                new[]
                {
                    "project:Mezcladora_01",
                    "controller:6ES7 511-1AK02-0AB0",
                    "module:2:6ES7 521-1BH00-0AB0",
                    "module:3:6ES7 522-1BH01-0AB0",
                    "ip:192.168.1.10",
                    "protection:cpu",
                    "tags:3",
                },
                result.Created);
            Assert.Contains("PlugModule 2 OrderNumber:6ES7 521-1BH00-0AB0/V2.2", engine.Calls);
            Assert.Contains("PlugModule 3 OrderNumber:6ES7 522-1BH01-0AB0/V9.9", engine.Calls);
            Assert.Contains("CreateTag DI_001 Bool %I0.1", engine.Calls);
            Assert.Contains("CreateTag DO_000 Bool %Q2.0", engine.Calls);
            Assert.Equal("Save", engine.Calls.Last());
            // With a password the protection is set, never removed.
            Assert.Contains("Protect", engine.Calls);
            Assert.DoesNotContain("Unprotect", engine.Calls);
        }

        [Fact]
        public async Task Scenario2_AModuleThePlatformDoesNotKnowIsReportedAndTheRestIsCreated()
        {
            var engine = new FakeEngine();
            engine.MissingFromCatalog.Add("6ES7 522-1BH01-0AB0");

            var result = await Creator(engine).CreateAsync(Input());

            Assert.Empty(result.Errors);
            Assert.Contains("module:2:6ES7 521-1BH00-0AB0", result.Created);
            Assert.Contains("tags:2", result.Created);
            var module = result.NotCreated.Single(item => item.Item == "module:3:6ES7 522-1BH01-0AB0");
            Assert.Contains("ranura 3", module.ManualInstruction);
            Assert.Contains("DO_000", module.ManualInstruction);
        }

        [Fact]
        public async Task Scenario2_TheOriginalMessageOfAFailedInsertionIsKept()
        {
            var engine = new FakeEngine();
            engine.SlotsThatFail.Add(2);

            var result = await Creator(engine).CreateAsync(Input());

            var module = result.NotCreated.Single(item => item.Item.StartsWith("module:2:", StringComparison.Ordinal));
            Assert.Contains("cannot be plugged", module.OriginalMessage);
            Assert.Contains("module:3:6ES7 522-1BH01-0AB0", result.Created);
        }

        [Fact]
        public async Task Scenario3_AnExistingProjectIsNotOverwrittenAndTheEngineIsNotTouched()
        {
            var folder = Path.Combine(_work, "Mezcladora_01");
            Directory.CreateDirectory(folder);
            var existing = Path.Combine(folder, "Mezcladora_01.ap20");
            File.WriteAllText(existing, "original");
            var engine = new FakeEngine();

            var result = await Creator(engine).CreateAsync(Input());

            Assert.Null(result.ProjectPath);
            Assert.Contains("no se sobrescribe", Assert.Single(result.Errors).Message);
            Assert.Empty(engine.Calls);
            Assert.Equal("original", File.ReadAllText(existing));
        }

        [Fact]
        public async Task Scenario4_ThePasswordNeverAppearsInTheOutputOrTheLog()
        {
            var engine = new FakeEngine();

            var result = await Creator(engine).CreateAsync(Input());

            Assert.Equal(Password.Length, engine.PasswordLength);
            Assert.DoesNotContain(Password, ContractJson.Serialize(result));
            Assert.NotEmpty(_log);
            Assert.All(_log, line => Assert.DoesNotContain(Password, line));
        }

        [Fact]
        public async Task Scenario4_ARejectedPasswordIsReportedWithTheOriginalTextAndThePasswordMasked()
        {
            var engine = new FakeEngine { ProtectFailure = $"The password '{Password}' does not meet the policy." };

            var result = await Creator(engine).CreateAsync(Input());

            var item = result.NotCreated.Single(entry => entry.Item == "protection:cpu");
            Assert.Contains("does not meet the policy", item.OriginalMessage);
            Assert.Contains("***", item.OriginalMessage);
            // TESIS-TASK-C1-S7-1200-PROTECCION, scenario 2: the project is left without
            // protection, so that it compiles, and the engineer is told.
            Assert.Contains("Unprotect", engine.Calls);
            Assert.Contains("sin protección", item.ManualInstruction);
            Assert.DoesNotContain("protection:cpu", result.Created);
            Assert.DoesNotContain(Password, ContractJson.Serialize(result));
            Assert.All(_log, line => Assert.DoesNotContain(Password, line));
        }

        // TESIS-TASK-C1-S7-1200-PROTECCION, scenario 1: without a password the project is
        // created without CPU protection, and the engineer is told how to turn it on.
        [Theory]
        [InlineData(null)]
        [InlineData("")]
        public async Task Protection_Scenario1_WithoutThePasswordTheProtectionIsRemovedAndTheEngineerIsTold(string? password)
        {
            var engine = new FakeEngine();

            var result = await Creator(engine, password: password).CreateAsync(Input());

            Assert.Empty(result.Errors);
            Assert.Contains("Unprotect", engine.Calls);
            Assert.DoesNotContain("Protect", engine.Calls);
            Assert.DoesNotContain("protection:cpu", result.Created);
            var item = result.NotCreated.Single(entry => entry.Item == "protection:cpu");
            Assert.Contains("sin protección", item.ManualInstruction);
            Assert.Contains("Protección y seguridad", item.ManualInstruction);
            Assert.Contains("PLC_TIA_CPU_PASSWORD", item.ManualInstruction);
            Assert.Null(item.OriginalMessage);
            Assert.Equal("Save", engine.Calls.Last());
        }

        // Scenario 3: when Openness does not let the protection be removed, the engineer gets
        // the manual step with the text of the platform.
        [Theory]
        [InlineData(null)]
        [InlineData(Password)]
        public async Task Protection_Scenario3_WhenTheProtectionCannotBeRemovedTheManualStepKeepsTheOriginalText(string? password)
        {
            var engine = new FakeEngine { UnprotectFailure = "The configuration is locked." };
            if (password != null)
            {
                engine.ProtectFailure = $"The password '{Password}' does not meet the policy.";
            }

            var result = await Creator(engine, password: password).CreateAsync(Input());

            Assert.Empty(result.Errors);
            var item = result.NotCreated.Single(entry => entry.Item == "protection:cpu");
            Assert.Contains("a mano", item.ManualInstruction);
            Assert.Contains("no compila", item.ManualInstruction);
            Assert.Contains("The configuration is locked.", item.OriginalMessage);
            Assert.DoesNotContain(Password, ContractJson.Serialize(result));
            Assert.Contains("tags:3", result.Created);
        }

        [Fact]
        public async Task Protection_ACpuWithoutProtectionServicesIsReportedAsItWas()
        {
            var engine = new FakeEngine { OffersProtection = false };

            var result = await Creator(engine, password: null).CreateAsync(Input());

            var item = result.NotCreated.Single(entry => entry.Item == "protection:cpu");
            Assert.Contains("no ofrece", item.ManualInstruction);
        }

        [Fact]
        public async Task WhenTheSessionDoesNotOpenTheErrorAsksForTheEngineer()
        {
            var engine = new FakeEngine();

            var result = await Creator(engine, connects: false).CreateAsync(Input());

            Assert.Null(result.ProjectPath);
            Assert.Contains("TIA Portal", Assert.Single(result.Errors).Message);
            Assert.Empty(engine.Calls);
        }
    }
}
