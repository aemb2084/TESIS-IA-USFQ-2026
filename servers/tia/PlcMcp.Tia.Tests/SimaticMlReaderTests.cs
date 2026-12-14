using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Xml.Linq;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Ladder;
using Xunit;

namespace PlcMcp.Tia.Tests
{
    /// <summary>
    /// TESIS-TASK-C2-LECTORES: the reader of SimaticML turns the networks of an exported block into
    /// neutral Ladder networks. It is a pure function over XML: no TIA Portal is needed. A network
    /// outside the model comes back unsupported with its reason and its XML; it is never approximated.
    /// </summary>
    public class SimaticMlReaderTests
    {
        private static readonly XNamespace Flg = "http://www.siemens.com/automation/Openness/SW/NetworkSource/FlgNet/v5";

        public static IEnumerable<object[]> Fixtures() => Directory
            .GetFiles(Path.Combine(TiaPlatformFixture.RepoRoot(), "schemas", "fixtures", "ladder_block", "valid"), "*.json")
            .Select(file => new object[] { Path.GetFileNameWithoutExtension(file) });

        private static XDocument Feasibility(string folder, string file) => XDocument.Load(Path.Combine(
            TiaPlatformFixture.RepoRoot(), "servers", "tia", "PlcMcp.Tia.Tests", "Feasibility", folder, file));

        private static XDocument Written(LadderBlock block)
        {
            var written = new SimaticMlWriter().Write(block);
            Assert.Empty(written.Errors);
            return XDocument.Parse(written.Text!);
        }

        private static string Json(object value) => ContractJson.Serialize(value);

        private static LadderCondition Contact(string operand) => new LadderCondition { Instruction = LadderInstructions.NormallyOpen, Operand = operand };

        private static LadderCondition Or(params List<LadderCondition>[] branches) =>
            new LadderCondition { Instruction = LadderInstructions.Or, Branches = branches.ToList() };

        // Scenario 1: every valid fixture, written by the writer of C5 and read back, is the same block.
        [Theory]
        [MemberData(nameof(Fixtures))]
        public void Scenario1_EveryFixtureSurvivesTheRoundTrip(string fixture)
        {
            var original = SimaticMlWriterTests.Fixture(fixture);

            var read = SimaticMlReader.Read(Written(original));

            Assert.All(read.Networks, network => Assert.Equal(NetworkStatus.Converted, network.Status));
            Assert.Equal(Enumerable.Range(1, original.Networks.Count), read.Networks.Select(network => network.Index));
            Assert.NotNull(read.Block);
            // An initial value of zero or false is the default and is not kept (see ReadSymbols.IsDefault).
            foreach (var variable in original.Interface.Inputs.Concat(original.Interface.Outputs).Concat(original.Interface.Statics))
            {
                variable.Initial = ReadSymbols.IsDefault(variable.Initial) ? null : variable.Initial;
            }
            Assert.Equal(Json(original), Json(read.Block!));
        }

        // What TIA Portal exports for a block the product imported is read as the same block.
        [Fact]
        public void TheExportOfTiaPortalForABlockOfTheProductIsTheSameBlock()
        {
            var read = SimaticMlReader.Read(Feasibility("exported", "Motor_Arranque_Paro.xml"));

            Assert.Equal(Json(SimaticMlWriterTests.Fixture("arranque_paro")), Json(read.Block!));
            Assert.Equal("LAD", read.Language);
        }

        // Measured in TESIS-TASK-C2-EXPORTAR-BLOQUE: TIA Portal does not keep nested branches as
        // they were imported. It exports one union with three inputs, two of which share their
        // first contact. It is the same logic, and it is read back as the nested block.
        [Fact]
        public void TheSingleUnionTiaPortalExportsForNestedBranchesIsTheNestedBlock()
        {
            var original = SimaticMlWriterTests.Fixture("ramas_anidadas");
            var document = Written(original);
            document.Descendants(Flg + "FlgNet").Single().ReplaceWith(XElement.Load(Path.Combine(
                TiaPlatformFixture.RepoRoot(), "servers", "tia", "PlcMcp.Tia.Tests", "Feasibility", "exported", "Permiso_Marcha.FlgNet.xml")));

            var read = SimaticMlReader.Read(document);

            Assert.Equal(NetworkStatus.Converted, read.Networks.Single().Status);
            Assert.Equal(Json(original), Json(read.Block!));
        }

        // A contact that two branches share without being their beginning is not a tree.
        [Fact]
        public void Scenario4_ABridgeBetweenBranchesIsUnsupported()
        {
            var document = Written(SimaticMlWriterTests.Fixture("ramas_anidadas"));
            var network = XElement.Load(Path.Combine(
                TiaPlatformFixture.RepoRoot(), "servers", "tia", "PlcMcp.Tia.Tests", "Feasibility", "exported", "Permiso_Marcha.FlgNet.xml"));
            // The third input of the union now comes from the contact of the first branch (28).
            var third = network.Descendants(Flg + "Wire").Single(wire => wire.Elements(Flg + "NameCon").Any(con => (string)con.Attribute("Name") == "in3"));
            third.Elements(Flg + "NameCon").Single(con => (string)con.Attribute("Name") == "in3").Remove();
            network.Descendants(Flg + "Wire").Single(wire => wire.Elements(Flg + "NameCon").Any(con => (string)con.Attribute("UId") == "28" && (string)con.Attribute("Name") == "out"))
                .Add(new XElement(Flg + "NameCon", new XAttribute("UId", "31"), new XAttribute("Name", "in3")));
            document.Descendants(Flg + "FlgNet").Single().ReplaceWith(network);

            var read = SimaticMlReader.Read(document);

            Assert.Equal(NetworkStatus.Unsupported, read.Networks.Single().Status);
            Assert.Null(read.Block);
        }

        // Scenario 2: the block the author drew in the editor. Its wires come in another order
        // and the editor leaves an empty network at the end.
        [Fact]
        public void Scenario2_TheHandmadeBlockIsReadAndItsEmptyNetworkIsNotAnError()
        {
            var read = SimaticMlReader.Read(Feasibility("handmade", "CONTROL_BLOCK.xml"));

            Assert.Equal("CONTROL_BLOCK", read.Name);
            Assert.Equal(new[] { NetworkStatus.Converted, NetworkStatus.Empty }, read.Networks.Select(network => network.Status));
            Assert.Equal(new[] { 1, 2 }, read.Networks.Select(network => network.Index));
            Assert.Equal(
                "{\"title\":\"\",\"conditions\":[{\"instruction\":\"OR\",\"branches\":[[{\"instruction\":\"NO\",\"operand\":\"ON\"}],[{\"instruction\":\"NO\",\"operand\":\"OUT\"}]]},"
                + "{\"instruction\":\"NC\",\"operand\":\"OFF\"}],\"outputs\":[{\"instruction\":\"COIL\",\"operand\":\"OUT\"}]}",
                Json(read.Networks[0].Network!));
            Assert.NotNull(read.Block);
            Assert.Single(read.Block!.Networks);
            Assert.Equal(new[] { "ON", "OFF" }, read.Block.Interface.Inputs.Select(variable => variable.Name));
            Assert.All(read.Block.Interface.Inputs, variable => Assert.Equal(LadderTypes.Bool, variable.Type));
        }

        // The same block goes through the verifier of mcp-dominio (servers/dominio/tests/test_read_blocks.py).
        [Fact]
        public void Scenario2_TheHandmadeBlockIsTheOneTheVerifierChecks()
        {
            var expected = ContractJson.Deserialize<LadderBlock>(File.ReadAllText(Path.Combine(
                TiaPlatformFixture.RepoRoot(), "servers", "tia", "PlcMcp.Tia.Tests", "Feasibility", "handmade", "CONTROL_BLOCK.ladder.json")));

            var read = SimaticMlReader.Read(Feasibility("handmade", "CONTROL_BLOCK.xml"));

            Assert.Equal(Json(expected), Json(read.Block!));
        }

        [Fact]
        public void Scenario2_ACallInTheHandmadeMainIsUnsupportedWithItsXml()
        {
            var read = SimaticMlReader.Read(Feasibility("handmade", "Main.xml"));

            Assert.Equal(new[] { NetworkStatus.Unsupported, NetworkStatus.Empty }, read.Networks.Select(network => network.Status));
            Assert.Contains("CONTROL_BLOCK", read.Networks[0].Reason);
            Assert.Contains("<CallInfo", read.Networks[0].Source);
            Assert.Null(read.Networks[0].Network);
            Assert.Null(read.Block);
        }

        // A block that is not Ladder is one unsupported entry with its text rebuilt from the tokens.
        [Fact]
        public void ABlockInSclIsOneUnsupportedEntryWithItsText()
        {
            var read = SimaticMlReader.Read(Feasibility("exported", "Escalar_FC.xml"));

            Assert.Equal("SCL", read.Language);
            var entry = Assert.Single(read.Networks);
            Assert.Equal(NetworkStatus.Unsupported, entry.Status);
            Assert.Contains("SCL", entry.Reason);
            Assert.Contains("IF #Crudo < 0 THEN", entry.Source);
            Assert.Contains("#Escalar_FC := #Minimo;", entry.Source);
            Assert.Contains("END_IF;", entry.Source);
            Assert.Null(read.Block);
            Assert.Equal(new[] { "Crudo", "Minimo", "Maximo" }, read.Interface!.Inputs.Select(variable => variable.Name));
        }

        // Scenario 3: a part outside the model does not stop the other networks.
        [Fact]
        public void Scenario3_APartOutsideTheModelIsUnsupportedAndTheRestIsConverted()
        {
            var document = Written(SimaticMlWriterTests.Fixture("temporizador"));
            var first = document.Descendants(Flg + "FlgNet").First();
            first.Descendants(Flg + "Part").First(part => (string)part.Attribute("Name") == "Coil").SetAttributeValue("Name", "Sr");

            var read = SimaticMlReader.Read(document);

            Assert.Equal(NetworkStatus.Unsupported, read.Networks[0].Status);
            Assert.Contains("Sr", read.Networks[0].Reason);
            Assert.Contains("<FlgNet", read.Networks[0].Source);
            Assert.All(read.Networks.Skip(1), network => Assert.Equal(NetworkStatus.Converted, network.Status));
            Assert.Null(read.Block);
        }

        // Scenario 4: three levels of parallel branches are outside the model.
        [Fact]
        public void Scenario4_ThreeLevelsOfBranchesAreUnsupported()
        {
            var block = SimaticMlWriterTests.Fixture("arranque_paro");
            block.Networks[0].Conditions = new List<LadderCondition>
            {
                Or(
                    new List<LadderCondition> { Contact("Arranque") },
                    new List<LadderCondition>
                    {
                        Or(
                            new List<LadderCondition> { Contact("Paro") },
                            new List<LadderCondition> { Or(new List<LadderCondition> { Contact("Motor") }, new List<LadderCondition> { Contact("Arranque") }) }),
                    }),
            };

            var read = SimaticMlReader.Read(Written(block));

            var network = Assert.Single(read.Networks);
            Assert.Equal(NetworkStatus.Unsupported, network.Status);
            Assert.Contains("niveles", network.Reason);
            Assert.Null(read.Block);
        }

        // Scenario 4: a coil fed from the Q output of a timer is common in the editor and is not
        // a series of conditions: it is not turned into something similar.
        [Fact]
        public void Scenario4_AnOutputChainedAfterABoxIsUnsupported()
        {
            var document = Written(SimaticMlWriterTests.Fixture("temporizador"));
            var network = document.Descendants(Flg + "FlgNet").ElementAt(1);
            var timer = network.Descendants(Flg + "Part").Single(part => (string)part.Attribute("Name") == "TON");
            var wire = network.Descendants(Flg + "Wire").Single(candidate => candidate.Elements(Flg + "NameCon")
                .Any(con => (string)con.Attribute("UId") == (string)timer.Attribute("UId") && (string)con.Attribute("Name") == "Q"));
            wire.Elements(Flg + "OpenCon").Remove();
            wire.Add(new XElement(Flg + "NameCon", new XAttribute("UId", "90"), new XAttribute("Name", "in")));
            network.Element(Flg + "Parts")!.Add(
                new XElement(Flg + "Access", new XAttribute("Scope", "LocalVariable"), new XAttribute("UId", "91"),
                    new XElement(Flg + "Symbol", new XElement(Flg + "Component", new XAttribute("Name", "Motor")))),
                new XElement(Flg + "Part", new XAttribute("Name", "Coil"), new XAttribute("UId", "90")));
            network.Element(Flg + "Wires")!.Add(new XElement(Flg + "Wire", new XAttribute("UId", "92"),
                new XElement(Flg + "IdentCon", new XAttribute("UId", "91")),
                new XElement(Flg + "NameCon", new XAttribute("UId", "90"), new XAttribute("Name", "operand"))));

            var read = SimaticMlReader.Read(document);

            Assert.Equal(NetworkStatus.Converted, read.Networks[0].Status);
            Assert.Equal(NetworkStatus.Unsupported, read.Networks[1].Status);
            Assert.Contains("salida", read.Networks[1].Reason);
            Assert.Null(read.Block);
        }

        [Theory]
        // A global tag or a member of a structure is not a variable of the interface of an FB.
        [InlineData("GlobalVariable", "Arranque", null, "Arranque")]
        [InlineData("LocalVariable", "Arranque", "Estado", "Arranque.Estado")]
        [InlineData("LocalVariable", "NoDeclarada", null, "NoDeclarada")]
        public void Scenario4_AnOperandOutsideTheInterfaceIsUnsupported(string scope, string name, string? member, string shown)
        {
            var document = Written(SimaticMlWriterTests.Fixture("arranque_paro"));
            var access = document.Descendants(Flg + "Access").First();
            access.SetAttributeValue("Scope", scope);
            var symbol = access.Element(Flg + "Symbol")!;
            symbol.RemoveNodes();
            symbol.Add(new XElement(Flg + "Component", new XAttribute("Name", name)));
            if (member != null)
            {
                symbol.Add(new XElement(Flg + "Component", new XAttribute("Name", member)));
            }

            var read = SimaticMlReader.Read(document);

            var network = Assert.Single(read.Networks);
            Assert.Equal(NetworkStatus.Unsupported, network.Status);
            Assert.Contains(shown, network.Reason);
            Assert.Null(read.Block);
        }

        // The preset the editor writes is a time literal in its own units.
        [Theory]
        [InlineData("T#5S", 5000)]
        [InlineData("T#1M30S", 90000)]
        [InlineData("T#250MS", 250)]
        [InlineData("t#1h", 3600000)]
        [InlineData("T#2S_500MS", 2500)]
        public void TheTimeLiteralsOfTheEditorAreMilliseconds(string literal, int milliseconds)
        {
            var document = Written(SimaticMlWriterTests.Fixture("temporizador"));
            document.Descendants(Flg + "ConstantValue").Single(value => value.Value.StartsWith("T#", StringComparison.Ordinal)).Value = literal;

            var read = SimaticMlReader.Read(document);

            Assert.Equal(milliseconds, read.Block!.Networks[1].Outputs.Single().PresetMs);
        }

        [Fact]
        public void ATimerWhosePresetIsNotAConstantIsUnsupported()
        {
            var document = Written(SimaticMlWriterTests.Fixture("temporizador"));
            var preset = document.Descendants(Flg + "Access").Single(access => (string)access.Attribute("Scope") == "TypedConstant");
            preset.SetAttributeValue("Scope", "LocalVariable");
            preset.RemoveNodes();
            preset.Add(new XElement(Flg + "Symbol", new XElement(Flg + "Component", new XAttribute("Name", "Arranque"))));

            var read = SimaticMlReader.Read(document);

            Assert.Equal(NetworkStatus.Unsupported, read.Networks[1].Status);
            Assert.Contains("preajuste", read.Networks[1].Reason);
        }

        // An OB works on global tags: there is no interface to check them against, so plain tags
        // are accepted and no whole block is built.
        [Fact]
        public void ANetworkOfAnObOverGlobalTagsIsConvertedWithoutAWholeBlock()
        {
            var document = Written(SimaticMlWriterTests.Fixture("arranque_paro"));
            var block = document.Root!.Element("SW.Blocks.FB")!;
            block.Name = "SW.Blocks.OB";
            block.Descendants().Where(element => element.Name.LocalName == "Member").Remove();
            foreach (var access in document.Descendants(Flg + "Access"))
            {
                access.SetAttributeValue("Scope", "GlobalVariable");
            }

            var read = SimaticMlReader.Read(document);

            var network = Assert.Single(read.Networks);
            Assert.Equal(NetworkStatus.Converted, network.Status);
            Assert.Equal("Motor", network.Network!.Outputs.Single().Operand);
            Assert.Null(read.Block);
        }
    }
}
