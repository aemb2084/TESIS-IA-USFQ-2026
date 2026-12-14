using System.Xml.Linq;
using PlcMcp.Common.Contract;

namespace PlcMcp.Logix.Tests;

/// <summary>
/// TESIS-TASK-C1-CREAR-PROYECTO: the deterministic L5X of mcp-logix, without Studio 5000.
/// The sample text below is written for these tests; it is not a Rockwell file.
/// </summary>
public class L5xTests
{
    internal const string OwnSample = """
        <?xml version="1.0" encoding="UTF-8" standalone="yes"?>
        <RSLogix5000Content SchemaRevision="1.0" SoftwareRevision="38.01" TargetName="Demo" TargetType="Controller">
        <Controller Use="Target" Name="Demo" ProcessorType="1756-L85E" MajorRev="38" MinorRev="11">
        <Modules>
        <Module Name="Local" CatalogNumber="1756-L85E" Vendor="1" ProductType="14" ProductCode="168" Major="38" Minor="11" ParentModule="Local" ParentModPortId="1" Inhibited="false" MajorFault="true">
        <EKey State="Disabled"/>
        <Ports>
        <Port Id="1" Address="0" Type="ICP" Upstream="false">
        <Bus Size="17"/>
        </Port>
        <Port Id="2" Type="Ethernet" Upstream="false">
        <Bus/>
        </Port>
        </Ports>
        </Module>
        <Module Name="Entradas" CatalogNumber="TEST-DI16" Vendor="1" ProductType="7" ProductCode="2" Major="2" Minor="1" ParentModule="Local" ParentModPortId="1" Inhibited="false" MajorFault="false">
        <EKey State="CompatibleModule"/>
        <Ports>
        <Port Id="1" Address="5" Type="ICP" Upstream="true"/>
        </Ports>
        <Communications CommMethod="536870913">
        <Connections>
        <Connection Name="Input" RPI="20000" Type="Input">
        <InputTag ExternalAccess="Read/Write">
        <Data Format="Decorated">
        <Structure DataType="AB:TEST_DI:I:0">
        <DataValueMember Name="Fault" DataType="DINT" Radix="Binary" Value="0"/>
        <DataValueMember Name="Data" DataType="DINT" Radix="Binary" Value="0"/>
        </Structure>
        </Data>
        </InputTag>
        </Connection>
        </Connections>
        </Communications>
        </Module>
        <Module Name="Analogicas" CatalogNumber="TEST-AO2" Vendor="1" ProductType="10" ProductCode="4" Major="1" Minor="1" ParentModule="Local" ParentModPortId="1" Inhibited="false" MajorFault="false">
        <EKey State="Disabled"/>
        <Ports>
        <Port Id="1" Address="6" Type="ICP" Upstream="true"/>
        </Ports>
        <Communications CommMethod="536870914">
        <Connections>
        <Connection Name="Output" RPI="20000" Type="Output">
        <InputTag ExternalAccess="Read/Write">
        <Data Format="Decorated">
        <Structure DataType="AB:TEST_AO:I:0">
        <DataValueMember Name="Ch0Data" DataType="REAL" Radix="Float" Value="0.0"/>
        <DataValueMember Name="Ch1Data" DataType="REAL" Radix="Float" Value="0.0"/>
        </Structure>
        </Data>
        </InputTag>
        <OutputTag ExternalAccess="Read/Write">
        <Data Format="Decorated">
        <Structure DataType="AB:TEST_AO:O:0">
        <DataValueMember Name="Ch0Data" DataType="REAL" Radix="Float" Value="0.0"/>
        <DataValueMember Name="Ch1Data" DataType="REAL" Radix="Float" Value="0.0"/>
        </Structure>
        </Data>
        </OutputTag>
        </Connection>
        </Connections>
        </Communications>
        </Module>
        <Module Name="SinConexion" CatalogNumber="TEST-BARE" Vendor="1" ProductType="12" ProductCode="1" Major="1" Minor="1" ParentModule="Local" ParentModPortId="1" Inhibited="false" MajorFault="false">
        <EKey State="Disabled"/>
        <Ports>
        <Port Id="1" Address="7" Type="ICP" Upstream="true"/>
        </Ports>
        </Module>
        </Modules>
        <Tags/>
        </Controller>
        </RSLogix5000Content>
        """;

    private static IReadOnlyDictionary<string, ModuleTemplate> Templates() => ModuleTemplateReader.Parse(OwnSample);

    // ---------------------------------------------------------------- templates

    [Fact]
    public void TheReaderKeepsOnlyModulesWithACompleteConnectionStructure()
    {
        var templates = Templates();
        Assert.Equal(new[] { "TEST-AO2", "TEST-DI16" }, templates.Keys.OrderBy(k => k, StringComparer.Ordinal));
    }

    [Fact]
    public void ATemplateCarriesTheIdentityRevisionAndConnectionOfItsModule()
    {
        var template = Templates()["TEST-DI16"];
        Assert.Equal((1, 7, 2, 2, 1), (template.Vendor, template.ProductType, template.ProductCode, template.Major, template.Minor));
        Assert.StartsWith("<Communications", template.CommunicationsXml);
        Assert.EndsWith("</Communications>", template.CommunicationsXml);
        Assert.Contains("Data", template.InputMembers);
        Assert.Empty(template.OutputMembers);
    }

    [Fact]
    public void TemplatesAreReadFromAFolderOfSamplesAndAMissingFolderGivesNone()
    {
        var folder = Directory.CreateTempSubdirectory("plcmcp-samples-").FullName;
        try
        {
            File.WriteAllText(Path.Combine(folder, "own.L5X"), OwnSample);
            File.WriteAllText(Path.Combine(folder, "notes.txt"), "ignored");
            Assert.Equal(2, ModuleTemplateReader.FromFolder(folder).Count);
        }
        finally
        {
            Directory.Delete(folder, true);
        }
        Assert.Empty(ModuleTemplateReader.FromFolder(Path.Combine(folder, "missing")));
    }

    // ---------------------------------------------------------------- alias forms

    [Theory]
    [InlineData("TEST-DI16", "DI", 1, 0, "Local:1:I.Data.0")]
    [InlineData("TEST-DI16", "DI", 3, 15, "Local:3:I.Data.15")]
    [InlineData("TEST-AO2", "AO", 4, 1, "Local:4:O.Ch1Data")]
    [InlineData("TEST-AO2", "AI", 4, 0, "Local:4:I.Ch0Data")]
    public void TheAliasOfATagComesFromTheStructureOfTheTemplate(
        string catalog, string kind, int slot, int channel, string alias) =>
        Assert.Equal(alias, AliasForms.For(Templates()[catalog], kind, slot, channel));

    [Fact]
    public void ADirectionTheTemplateDoesNotHaveGivesNoAlias() =>
        Assert.Null(AliasForms.For(Templates()["TEST-DI16"], "DO", 1, 0));

    // ---------------------------------------------------------------- generated L5X

    [Fact]
    public void AModuleImportIsAPartialImportFileWithTheSlotIdentityAndConnection()
    {
        var module = new ModuleSpec { Slot = 3, CatalogRef = "TEST-DI16", Kind = "DI", Channels = 16 };

        var document = XDocument.Parse(L5xWriter.ModuleImport(module, Templates()["TEST-DI16"]));

        var root = document.Root!;
        Assert.Equal("Module", root.Attribute("TargetType")!.Value);
        Assert.Equal("true", root.Attribute("ContainsContext")!.Value);
        var element = root.Descendants("Module").Single();
        Assert.Equal("DI_Slot03", element.Attribute("Name")!.Value);
        Assert.Equal(root.Attribute("TargetName")!.Value, element.Attribute("Name")!.Value);
        Assert.Equal("2", element.Attribute("ProductCode")!.Value);
        Assert.Equal("3", element.Descendants("Port").Single().Attribute("Address")!.Value);
        Assert.Equal("Disabled", element.Element("EKey")!.Attribute("State")!.Value);
        Assert.NotNull(element.Element("Communications"));
    }

    [Fact]
    public void ATagsImportHoldsOneAliasPerTag()
    {
        var aliases = new[]
        {
            new TagAlias("DI_000", "Local:1:I.Data.0", "DI"),
            new TagAlias("AO_001", "Local:4:O.Ch1Data", "AO"),
        };

        var document = XDocument.Parse(L5xWriter.TagsImport(aliases));

        Assert.Equal("Tag", document.Root!.Attribute("TargetType")!.Value);
        var tags = document.Root.Descendants("Tag").ToList();
        Assert.Equal(new[] { "DI_000", "AO_001" }, tags.Select(t => t.Attribute("Name")!.Value));
        Assert.All(tags, t => Assert.Equal("Alias", t.Attribute("TagType")!.Value));
        Assert.Equal("Local:4:O.Ch1Data", tags[1].Attribute("AliasFor")!.Value);
        Assert.Equal("Decimal", tags[0].Attribute("Radix")!.Value);
        Assert.Equal("Float", tags[1].Attribute("Radix")!.Value);
    }

    [Fact]
    public void TheControllerImportIsTheModuleTheSdkCreatedWithTheIpOnItsEthernetPort()
    {
        var document = XDocument.Parse(L5xWriter.ControllerImport(OwnSample, "192.168.1.10"));

        var local = document.Root!.Descendants("Module").Single();
        Assert.Equal("Local", local.Attribute("Name")!.Value);
        Assert.Equal("11", local.Attribute("Minor")!.Value);
        var ethernet = local.Descendants("Port").Single(p => p.Attribute("Type")!.Value == "Ethernet");
        Assert.Equal("192.168.1.10", ethernet.Attribute("Address")!.Value);
    }

    [Fact]
    public void AnExportWithoutALocalModuleIsAnError() =>
        Assert.Throws<InvalidDataException>(() => L5xWriter.ControllerImport("<RSLogix5000Content/>", "10.0.0.1"));

    [Fact]
    public void NamesAndAliasesAreEscapedAsXml()
    {
        var text = L5xWriter.TagsImport(new[] { new TagAlias("A", "Local:1:I.Data.0\" x=\"1", "DI") });
        var tag = XDocument.Parse(text).Root!.Descendants("Tag").Single();
        Assert.Equal("Local:1:I.Data.0\" x=\"1", tag.Attribute("AliasFor")!.Value);
        Assert.Null(tag.Attribute("x"));
    }
}
