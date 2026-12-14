using System.Collections.Generic;
using System.Linq;
using PlcMcp.Common.Contract;
using Xunit;

namespace PlcMcp.Tia.Tests
{
    /// <summary>
    /// TESIS-TASK-C1-CREAR-PROYECTO: the deterministic translation of a project_model into the
    /// plan of Openness calls, without TIA Portal.
    /// </summary>
    public class TiaPlanTests
    {
        internal static ProjectModel Model() => new ProjectModel
        {
            Platform = "tia",
            ProjectName = "Mezcladora_01",
            Controller = new ControllerSpec { CatalogRef = "6ES7 511-1AK02-0AB0", Firmware = "V2.9", Ip = "192.168.1.10" },
            Rack = new RackSpec { CatalogRef = "6ES7 590-1***0-0AA0", Slots = 32 },
            Modules = new List<ModuleSpec>
            {
                new ModuleSpec { Slot = 2, CatalogRef = "6ES7 521-1BH00-0AB0", Kind = "DI", Channels = 16, Firmware = "V2.2" },
                new ModuleSpec { Slot = 3, CatalogRef = "6ES7 522-1BH01-0AB0", Kind = "DO", Channels = 16 },
            },
            Tags = new List<TagSpec>
            {
                new TagSpec { Name = "DI_000", Kind = "DI", Slot = 2, Channel = 0 },
                new TagSpec { Name = "DI_001", Kind = "DI", Slot = 2, Channel = 1, Reserve = true },
                new TagSpec { Name = "DO_000", Kind = "DO", Slot = 3, Channel = 0 },
            },
        };

        [Fact]
        public void ThePlanListsTheOpennessCallsInOrder()
        {
            var plan = TiaPlan.Build(Model());
            Assert.Equal(
                new[]
                {
                    TiaStepKind.CreateProject, TiaStepKind.CreateStation,
                    TiaStepKind.PlugModule, TiaStepKind.PlugModule,
                    TiaStepKind.ConnectIp, TiaStepKind.Protect, TiaStepKind.CreateTagTable,
                    TiaStepKind.CreateTag, TiaStepKind.CreateTag, TiaStepKind.CreateTag,
                    TiaStepKind.Save,
                },
                plan.Select(step => step.Kind));
        }

        // TESIS-TASK-C1-S7-1200-PROTECCION: the same plan serves an S7-1200; its modules name
        // their firmware because the catalog also has SIPLUS variants of each article.
        [Fact]
        public void TheFixtureOfAnS71200BecomesAPlanWithItsCpuAndItsModulesInSlots2To5()
        {
            var input = ContractJson.Deserialize<CreateProjectInput>(System.IO.File.ReadAllText(System.IO.Path.Combine(
                TiaPlatformFixture.RepoRoot(), "schemas", "fixtures", "create_project.input", "valid", "tia_s7_1200.json")));

            var plan = TiaPlan.Build(input.ProjectModel);

            var station = plan.Single(step => step.Kind == TiaStepKind.CreateStation);
            Assert.Equal("OrderNumber:6ES7 214-1AG40-0XB0/V4.6", station.TypeIdentifier);
            var modules = plan.Where(step => step.Kind == TiaStepKind.PlugModule).ToList();
            Assert.Equal(new[] { 2, 3, 4, 5 }, modules.Select(module => module.Slot));
            Assert.Equal(
                new[]
                {
                    "OrderNumber:6ES7 221-1BH32-0XB0/V2.0", "OrderNumber:6ES7 222-1BH32-0XB0/V2.0",
                    "OrderNumber:6ES7 231-4HD32-0XB0/V2.1", "OrderNumber:6ES7 232-4HD32-0XB0/V2.1",
                },
                modules.Select(module => module.TypeIdentifier));
            Assert.Single(plan, step => step.Kind == TiaStepKind.Protect);
        }

        [Fact]
        public void TheStationUsesTheTypeIdentifierOfTheCpuWithItsFirmware()
        {
            var station = TiaPlan.Build(Model()).Single(step => step.Kind == TiaStepKind.CreateStation);
            Assert.Equal("OrderNumber:6ES7 511-1AK02-0AB0/V2.9", station.TypeIdentifier);
            Assert.Equal("PLC_1", station.Name);
        }

        [Fact]
        public void AModuleWithFirmwareGetsItsTypeIdentifierAndOneWithoutIsLeftToTheCatalog()
        {
            var modules = TiaPlan.Build(Model()).Where(step => step.Kind == TiaStepKind.PlugModule).ToList();
            Assert.Equal(2, modules[0].Slot);
            Assert.Equal("OrderNumber:6ES7 521-1BH00-0AB0/V2.2", modules[0].TypeIdentifier);
            Assert.Equal("DI_Slot02", modules[0].Name);
            Assert.Equal(3, modules[1].Slot);
            Assert.Null(modules[1].TypeIdentifier);
            Assert.Equal("6ES7 522-1BH01-0AB0", modules[1].CatalogRef);
        }

        [Fact]
        public void TheIpAndEveryTagAreInThePlan()
        {
            var plan = TiaPlan.Build(Model());
            Assert.Equal("192.168.1.10", plan.Single(step => step.Kind == TiaStepKind.ConnectIp).Ip);
            var tags = plan.Where(step => step.Kind == TiaStepKind.CreateTag).ToList();
            Assert.Equal(new[] { "DI_000", "DI_001", "DO_000" }, tags.Select(tag => tag.Name));
            Assert.Equal(new[] { 2, 2, 3 }, tags.Select(tag => tag.Slot));
            Assert.Equal(new[] { 0, 1, 0 }, tags.Select(tag => tag.Channel));
        }

        [Theory]
        [InlineData("DI", 0, 0, "%I0.0", "Bool")]
        [InlineData("DI", 0, 9, "%I1.1", "Bool")]
        [InlineData("DI", 2, 15, "%I3.7", "Bool")]
        [InlineData("DO", 4, 15, "%Q5.7", "Bool")]
        [InlineData("AI", 256, 3, "%IW262", "Int")]
        [InlineData("AO", 10, 1, "%QW12", "Int")]
        public void TheTagAddressComesFromTheStartAddressOfTheModuleAndTheChannel(
            string kind, int start, int channel, string address, string dataType)
        {
            Assert.Equal(address, TiaAddress.Format(kind, start, channel));
            Assert.Equal(dataType, TiaAddress.DataType(kind));
        }
    }
}
