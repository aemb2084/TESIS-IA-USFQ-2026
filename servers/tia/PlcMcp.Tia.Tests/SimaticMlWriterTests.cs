using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Ladder;
using Xunit;

namespace PlcMcp.Tia.Tests
{
    /// <summary>
    /// TESIS-TASK-C5-TRADUCTORES: the neutral Ladder block as an FB in SimaticML, without TIA
    /// Portal. One test per instruction; the reference file of <c>References/</c> is this
    /// project's own. That TIA Portal accepts the files is a platform test.
    /// </summary>
    public class SimaticMlWriterTests
    {
        private static readonly XNamespace Flg = "http://www.siemens.com/automation/Openness/SW/NetworkSource/FlgNet/v5";
        private static readonly XNamespace Itf = "http://www.siemens.com/automation/Openness/SW/Interface/v5";
        private static readonly ILadderWriter Writer = new SimaticMlWriter();

        internal static LadderBlock Fixture(string name) =>
            ContractJson.Deserialize<LadderBlock>(File.ReadAllText(Path.Combine(
                TiaPlatformFixture.RepoRoot(), "schemas", "fixtures", "ladder_block", "valid", name + ".json")));

        private static XDocument Write(LadderBlock block)
        {
            var result = Writer.Write(block);
            Assert.Empty(result.Errors);
            return XDocument.Parse(result.Text!);
        }

        private static List<XElement> Networks(XDocument document) => document.Descendants(Flg + "FlgNet").ToList();

        /// <summary>A block with one network: the given conditions and outputs over a fixed interface.</summary>
        private static LadderBlock OneNetwork(List<LadderCondition> conditions, params LadderOutput[] outputs)
        {
            var block = new LadderBlock { Name = "Prueba", Description = "Bloque de prueba." };
            block.Interface.Inputs.Add(new LadderVariable { Name = "A", Type = LadderTypes.Bool });
            block.Interface.Inputs.Add(new LadderVariable { Name = "B", Type = LadderTypes.Bool });
            block.Interface.Inputs.Add(new LadderVariable { Name = "Valor", Type = LadderTypes.Int });
            block.Interface.Inputs.Add(new LadderVariable { Name = "Nivel", Type = LadderTypes.Real });
            block.Interface.Outputs.Add(new LadderVariable { Name = "Y", Type = LadderTypes.Bool });
            block.Interface.Outputs.Add(new LadderVariable { Name = "Resultado", Type = LadderTypes.Int });
            block.Interface.Statics.Add(new LadderVariable { Name = "Mem", Type = LadderTypes.Bool });
            block.Interface.Statics.Add(new LadderVariable { Name = "T1", Type = LadderTypes.Timer });
            block.Interface.Statics.Add(new LadderVariable { Name = "C1", Type = LadderTypes.Counter });
            block.Interface.Statics.Add(new LadderVariable { Name = "Espera", Type = LadderTypes.Time });
            block.Networks.Add(new LadderNetwork { Title = "Red de prueba", Conditions = conditions, Outputs = outputs.ToList() });
            return block;
        }

        private static List<LadderCondition> Series(params LadderCondition[] conditions) => conditions.ToList();

        private static LadderCondition Contact(string instruction, string operand) =>
            new LadderCondition { Instruction = instruction, Operand = operand };

        private static LadderOutput Coil(string operand = "Y") =>
            new LadderOutput { Instruction = LadderInstructions.Coil, Operand = operand };

        private static XElement OnlyNetwork(List<LadderCondition> conditions, params LadderOutput[] outputs)
        {
            var network = Assert.Single(Networks(Write(OneNetwork(conditions, outputs))));
            AssertWellWired(network);
            return network;
        }

        private static XElement Part(XElement network, string name) =>
            network.Descendants(Flg + "Part").Single(part => (string)part.Attribute("Name") == name);

        private static string Template(XElement part, string name) =>
            part.Elements(Flg + "TemplateValue").Single(value => (string)value.Attribute("Name") == name).Value;

        /// <summary>The symbol or constant wired to a pin of a part, as text.</summary>
        private static string? Wired(XElement network, XElement part, string pin)
        {
            var uid = (string)part.Attribute("UId");
            var wire = network.Descendants(Flg + "Wire").SingleOrDefault(candidate => candidate.Elements(Flg + "NameCon")
                .Any(con => (string)con.Attribute("UId") == uid && (string)con.Attribute("Name") == pin));
            if (wire == null)
            {
                return null;
            }
            if (wire.Element(Flg + "Powerrail") != null)
            {
                return "powerrail";
            }
            if (wire.Element(Flg + "OpenCon") != null)
            {
                return "open";
            }
            var ident = wire.Element(Flg + "IdentCon");
            if (ident != null)
            {
                var access = network.Descendants(Flg + "Access").Single(a => (string)a.Attribute("UId") == (string)ident.Attribute("UId"));
                var constant = access.Descendants(Flg + "ConstantValue").SingleOrDefault();
                return constant != null
                    ? constant.Value
                    : string.Join(".", access.Descendants(Flg + "Component").Select(component => (string)component.Attribute("Name")));
            }
            var other = wire.Elements(Flg + "NameCon").First(con => (string)con.Attribute("UId") != uid);
            var source = network.Descendants(Flg + "Part").Single(p => (string)p.Attribute("UId") == (string)other.Attribute("UId"));
            return (string)source.Attribute("Name") + "." + (string)other.Attribute("Name");
        }

        /// <summary>Every identifier is unique and every connection points at something that exists.</summary>
        private static void AssertWellWired(XElement network)
        {
            var ids = network.Descendants().Attributes("UId").Select(id => (string)id).ToList();
            var parts = new HashSet<string>(network.Element(Flg + "Parts")!.Elements(Flg + "Part").Select(part => (string)part.Attribute("UId")));
            var accesses = new HashSet<string>(network.Element(Flg + "Parts")!.Elements(Flg + "Access").Select(access => (string)access.Attribute("UId")));
            var declared = parts.Concat(accesses)
                .Concat(network.Descendants(Flg + "Wire").Select(wire => (string)wire.Attribute("UId")))
                .Concat(network.Descendants(Flg + "Instance").Select(instance => (string)instance.Attribute("UId")))
                .Concat(network.Descendants(Flg + "OpenCon").Select(open => (string)open.Attribute("UId")))
                .ToList();
            Assert.Equal(declared.Count, declared.Distinct().Count());
            Assert.All(network.Descendants(Flg + "NameCon"), con => Assert.Contains((string)con.Attribute("UId"), parts));
            Assert.All(network.Descendants(Flg + "IdentCon"), con => Assert.Contains((string)con.Attribute("UId"), accesses));
            Assert.All(network.Descendants(Flg + "Wire"), wire => Assert.True(wire.Elements().Count() >= 2));
            // Every access is wired exactly once, and no input pin has two sources.
            var identified = network.Descendants(Flg + "IdentCon").Select(con => (string)con.Attribute("UId")).ToList();
            Assert.Equal(accesses.OrderBy(id => id), identified.OrderBy(id => id));
            var pins = network.Descendants(Flg + "NameCon").Select(con => (string)con.Attribute("UId") + "." + (string)con.Attribute("Name")).ToList();
            Assert.Equal(pins.Count, pins.Distinct().Count());
            Assert.NotEmpty(ids);
        }

        // Scenario 1: start-stop with latch, against the own reference file.
        [Fact]
        public void Scenario1_StartStopMatchesTheReferenceFile()
        {
            var reference = XDocument.Load(Path.Combine(
                TiaPlatformFixture.RepoRoot(), "servers", "tia", "PlcMcp.Tia.Tests", "References", "arranque_paro.xml"));

            var written = Write(Fixture("arranque_paro"));

            Assert.True(XNode.DeepEquals(Normalized(reference), Normalized(written)), written.ToString());
        }

        // Scenario 2: a 5 s TON has its instance in the interface and its preset as a time.
        [Fact]
        public void Scenario2_ATimerHasItsInstanceInTheInterfaceAndItsPresetAsATime()
        {
            var document = Write(Fixture("temporizador"));

            var member = document.Descendants(Itf + "Member").Single(m => (string)m.Attribute("Name") == "Retardo");
            Assert.Equal("TON_TIME", (string)member.Attribute("Datatype"));
            Assert.Equal("Static", (string)member.Parent!.Attribute("Name"));
            var network = Networks(document)[1];
            AssertWellWired(network);
            var timer = Part(network, "TON");
            Assert.Equal("Time", Template(timer, "time_type"));
            Assert.Equal("Retardo", (string)timer.Element(Flg + "Instance")!.Element(Flg + "Component")!.Attribute("Name"));
            Assert.Equal("T#5000MS", Wired(network, timer, "PT"));
            Assert.Equal("Contact.out", Wired(network, timer, "IN"));
            Assert.Equal("open", Wired(network, timer, "ET"));
            // The third network reads the timer as Retardo.Q.
            var reading = Networks(document)[2];
            Assert.Equal("Retardo.Q", Wired(reading, Part(reading, "Contact"), "operand"));
        }

        // Scenario 3: the same block twice gives the same bytes.
        [Theory]
        [InlineData("arranque_paro")]
        [InlineData("temporizador")]
        [InlineData("contador")]
        [InlineData("comparacion")]
        [InlineData("aritmetica")]
        [InlineData("ramas_anidadas")]
        public void Scenario3_TheTranslationIsDeterministicAndWellWired(string fixture)
        {
            var first = Writer.Write(Fixture(fixture));
            var second = Writer.Write(Fixture(fixture));

            Assert.Empty(first.Errors);
            Assert.Equal(first.Text, second.Text);
            var document = XDocument.Parse(first.Text!);
            var networks = Networks(document);
            Assert.Equal(Fixture(fixture).Networks.Count, networks.Count);
            Assert.All(networks, AssertWellWired);
            var objectIds = document.Descendants().Attributes("ID").Select(id => (string)id).ToList();
            Assert.Equal(objectIds.Count, objectIds.Distinct().Count());
        }

        // Scenario 4: an instruction the writer cannot represent gives no file and names the network.
        [Fact]
        public void Scenario4_AnInstructionWithoutEquivalentGivesAnErrorAndNoFile()
        {
            var block = Fixture("temporizador");
            block.Networks[2].Outputs[0].Instruction = "JMP";

            var result = Writer.Write(block);

            Assert.Null(result.Text);
            var error = Assert.Single(result.Errors);
            Assert.Equal(Platforms.Tia, error.Platform);
            Assert.Equal("Motor_Retardo", error.Location.Block);
            Assert.Equal(3, error.Location.Network);
            Assert.Contains("JMP", error.Message);
        }

        [Fact]
        public void TheInterfaceKeepsTheOrderTheTypesAndTheInitialValues()
        {
            var block = Fixture("comparacion");
            block.Interface.Statics.Add(new LadderVariable { Name = "Espera", Type = LadderTypes.Time });
            block.Interface.Statics.Add(new LadderVariable { Name = "Cuenta", Type = LadderTypes.DInt });
            var document = Write(block);

            var sections = document.Descendants(Itf + "Section").ToDictionary(
                section => (string)section.Attribute("Name"),
                section => section.Elements(Itf + "Member").Select(member => (string)member.Attribute("Name") + ":" + (string)member.Attribute("Datatype")).ToList());

            Assert.Equal(new[] { "Input", "Output", "InOut", "Static", "Temp", "Constant" }, sections.Keys);
            Assert.Equal(new[] { "Nivel:Real", "Habilitado:Bool" }, sections["Input"]);
            Assert.Equal(new[] { "Bomba:Bool" }, sections["Output"]);
            Assert.Equal(new[] { "Minimo:Real", "Maximo:Real", "Espera:Time", "Cuenta:DInt" }, sections["Static"]);
            var minimum = document.Descendants(Itf + "Member").Single(member => (string)member.Attribute("Name") == "Minimo");
            Assert.Equal("20.0", minimum.Element(Itf + "StartValue")!.Value);
        }

        [Fact]
        public void NormallyOpenAndNormallyClosedContacts()
        {
            var network = OnlyNetwork(
                Series(Contact(LadderInstructions.NormallyOpen, "A"), Contact(LadderInstructions.NormallyClosed, "B")), Coil());

            var contacts = network.Descendants(Flg + "Part").Where(part => (string)part.Attribute("Name") == "Contact").ToList();
            Assert.Equal(2, contacts.Count);
            Assert.Null(contacts[0].Element(Flg + "Negated"));
            Assert.Equal("operand", (string)contacts[1].Element(Flg + "Negated")!.Attribute("Name"));
            Assert.Equal("powerrail", Wired(network, contacts[0], "in"));
            Assert.Equal("A", Wired(network, contacts[0], "operand"));
            Assert.Equal("Contact.out", Wired(network, contacts[1], "in"));
            Assert.Equal("Contact.out", Wired(network, Part(network, "Coil"), "in"));
            Assert.Equal("Y", Wired(network, Part(network, "Coil"), "operand"));
        }

        [Fact]
        public void ParallelBranchesNestTwoLevels()
        {
            var network = Assert.Single(Networks(Write(Fixture("ramas_anidadas"))));
            AssertWellWired(network);

            var joins = network.Descendants(Flg + "Part").Where(part => (string)part.Attribute("Name") == "O").ToList();
            Assert.Equal(2, joins.Count);
            Assert.All(joins, join => Assert.Equal("2", Template(join, "Card")));
            // The inner join closes Local/Remoto after Manual; the outer one closes it with Auto.
            Assert.Equal("O.out", Wired(network, joins[1], "in1"));
            Assert.Equal("Contact.out", Wired(network, joins[1], "in2"));
            var rail = network.Descendants(Flg + "Wire").Single(wire => wire.Element(Flg + "Powerrail") != null);
            Assert.Equal(2, rail.Elements(Flg + "NameCon").Count());
        }

        [Fact]
        public void ANetworkWithoutConditionsWiresTheOutputToThePowerRail()
        {
            var network = OnlyNetwork(Series(), Coil());

            Assert.Equal("powerrail", Wired(network, Part(network, "Coil"), "in"));
        }

        [Fact]
        public void SeveralOutputsShareTheEndOfTheSeries()
        {
            var network = OnlyNetwork(
                Series(Contact(LadderInstructions.NormallyOpen, "A")),
                Coil(),
                new LadderOutput { Instruction = LadderInstructions.Set, Operand = "Mem" });

            Assert.Equal("Contact.out", Wired(network, Part(network, "Coil"), "in"));
            Assert.Equal("Contact.out", Wired(network, Part(network, "SCoil"), "in"));
        }

        [Theory]
        [InlineData(LadderInstructions.Coil, "Coil")]
        [InlineData(LadderInstructions.Set, "SCoil")]
        [InlineData(LadderInstructions.Reset, "RCoil")]
        public void CoilSetAndReset(string instruction, string partName)
        {
            var network = OnlyNetwork(
                Series(Contact(LadderInstructions.NormallyOpen, "A")), new LadderOutput { Instruction = instruction, Operand = "Y" });

            Assert.Equal("Y", Wired(network, Part(network, partName), "operand"));
        }

        [Theory]
        [InlineData(LadderInstructions.RisingEdge, "PContact")]
        [InlineData(LadderInstructions.FallingEdge, "NContact")]
        public void EdgesAreEdgeContactsWithTheirMemoryBit(string instruction, string partName)
        {
            var network = OnlyNetwork(
                Series(new LadderCondition { Instruction = instruction, Operand = "A", Memory = "Mem" }), Coil());

            var edge = Part(network, partName);
            Assert.Equal("A", Wired(network, edge, "operand"));
            Assert.Equal("Mem", Wired(network, edge, "bit"));
            // Measured with TIA Portal V20: the power input of an edge contact is "pre", not "in".
            Assert.Equal("powerrail", Wired(network, edge, "pre"));
            Assert.Null(Wired(network, edge, "in"));
        }

        [Theory]
        [InlineData(LadderInstructions.Eq, "Eq")]
        [InlineData(LadderInstructions.Ne, "Ne")]
        [InlineData(LadderInstructions.Gt, "Gt")]
        [InlineData(LadderInstructions.Ge, "Ge")]
        [InlineData(LadderInstructions.Lt, "Lt")]
        [InlineData(LadderInstructions.Le, "Le")]
        public void Comparisons(string instruction, string partName)
        {
            var network = OnlyNetwork(
                Series(new LadderCondition { Instruction = instruction, Left = "Valor", Right = "10" }), Coil());

            var compare = Part(network, partName);
            Assert.Equal("Int", Template(compare, "SrcType"));
            Assert.Equal("powerrail", Wired(network, compare, "pre"));
            Assert.Equal("Valor", Wired(network, compare, "in1"));
            Assert.Equal("10", Wired(network, compare, "in2"));
            Assert.Equal(partName + ".out", Wired(network, Part(network, "Coil"), "in"));
        }

        [Fact]
        public void ARealComparisonWritesItsLiteralAsAReal()
        {
            var network = OnlyNetwork(
                Series(new LadderCondition { Instruction = LadderInstructions.Gt, Left = "Nivel", Right = "20" }), Coil());

            Assert.Equal("Real", Template(Part(network, "Gt"), "SrcType"));
            Assert.Equal("20.0", Wired(network, Part(network, "Gt"), "in2"));
        }

        [Theory]
        [InlineData(LadderInstructions.Ton, "TON", "TON_TIME")]
        [InlineData(LadderInstructions.Tof, "TOF", "TOF_TIME")]
        public void Timers(string instruction, string partName, string dataType)
        {
            var block = OneNetwork(
                Series(Contact(LadderInstructions.NormallyOpen, "A")),
                new LadderOutput { Instruction = instruction, Instance = "T1", PresetMs = 1500 });
            var document = Write(block);
            var network = Assert.Single(Networks(document));
            AssertWellWired(network);

            var timer = Part(network, partName);
            Assert.Equal("1.0", (string)timer.Attribute("Version"));
            Assert.Equal("T#1500MS", Wired(network, timer, "PT"));
            Assert.Equal("open", Wired(network, timer, "Q"));
            var member = document.Descendants(Itf + "Member").Single(m => (string)m.Attribute("Name") == "T1");
            Assert.Equal(dataType, (string)member.Attribute("Datatype"));
            Assert.Equal("1.0", (string)member.Attribute("Version"));
        }

        [Fact]
        public void ACountUpHasItsResetItsPresetAndItsInstance()
        {
            var document = Write(Fixture("contador"));
            var network = Networks(document)[0];
            AssertWellWired(network);

            var counter = Part(network, "CTU");
            Assert.Equal("Int", Template(counter, "value_type"));
            Assert.Equal("Contact.out", Wired(network, counter, "CU"));
            Assert.Equal("Reinicio", Wired(network, counter, "R"));
            Assert.Equal("10", Wired(network, counter, "PV"));
            Assert.Equal("open", Wired(network, counter, "Q"));
            Assert.Equal("open", Wired(network, counter, "CV"));
            var member = document.Descendants(Itf + "Member").Single(m => (string)m.Attribute("Name") == "Contador");
            Assert.Equal("CTU_INT", (string)member.Attribute("Datatype"));
            // The other networks read Contador.Q and Contador.CV.
            // Measured with TIA Portal V20: the output of a CTU instance is QU ("Tag #Contador.Q not defined").
            Assert.Equal("Contador.QU", Wired(Networks(document)[1], Part(Networks(document)[1], "Contact"), "operand"));
            Assert.Equal("Contador.CV", Wired(Networks(document)[2], Part(Networks(document)[2], "Move"), "in"));
        }

        [Fact]
        public void ACountDownLoadsItsPreset()
        {
            var block = OneNetwork(
                Series(Contact(LadderInstructions.NormallyOpen, "A")),
                new LadderOutput { Instruction = LadderInstructions.Ctd, Instance = "C1", Preset = 5, Reset = "B" });
            var document = Write(block);
            var network = Assert.Single(Networks(document));
            AssertWellWired(network);

            var counter = Part(network, "CTD");
            Assert.Equal("Contact.out", Wired(network, counter, "CD"));
            Assert.Equal("B", Wired(network, counter, "LD"));
            Assert.Equal("5", Wired(network, counter, "PV"));
            Assert.Equal("CTD_INT", (string)document.Descendants(Itf + "Member").Single(m => (string)m.Attribute("Name") == "C1").Attribute("Datatype"));
        }

        [Fact]
        public void TheOutputOfACountDownIsReadAsQd()
        {
            var block = OneNetwork(
                Series(Contact(LadderInstructions.NormallyOpen, "A")),
                new LadderOutput { Instruction = LadderInstructions.Ctd, Instance = "C1", Preset = 5, Reset = "B" });
            block.Networks.Add(new LadderNetwork
            {
                Title = "Vacío",
                Conditions = Series(Contact(LadderInstructions.NormallyOpen, "C1.Q")),
                Outputs = new List<LadderOutput> { Coil() },
            });

            var reading = Networks(Write(block))[1];

            Assert.Equal("C1.QD", Wired(reading, Part(reading, "Contact"), "operand"));
        }

        [Theory]
        [InlineData(LadderInstructions.Add, "Add")]
        [InlineData(LadderInstructions.Sub, "Sub")]
        [InlineData(LadderInstructions.Mul, "Mul")]
        [InlineData(LadderInstructions.Div, "Div")]
        public void Arithmetic(string instruction, string partName)
        {
            var network = OnlyNetwork(
                Series(Contact(LadderInstructions.NormallyOpen, "A")),
                new LadderOutput { Instruction = instruction, In1 = "Valor", In2 = "2", Out = "Resultado" });

            var box = Part(network, partName);
            Assert.Equal("Int", Template(box, "SrcType"));
            Assert.Equal("Contact.out", Wired(network, box, "en"));
            Assert.Equal("Valor", Wired(network, box, "in1"));
            Assert.Equal("2", Wired(network, box, "in2"));
            Assert.Equal("Resultado", Wired(network, box, "out"));
        }

        [Fact]
        public void Move()
        {
            var network = OnlyNetwork(
                Series(Contact(LadderInstructions.NormallyOpen, "A")),
                new LadderOutput { Instruction = LadderInstructions.Move, In = "Valor", Out = "Resultado" });

            var move = Part(network, "Move");
            Assert.Equal("1", Template(move, "Card"));
            Assert.Equal("Contact.out", Wired(network, move, "en"));
            Assert.Equal("Valor", Wired(network, move, "in"));
            Assert.Equal("Resultado", Wired(network, move, "out1"));
        }

        [Fact]
        public void TheTitleOfANetworkAndTheDescriptionOfTheBlockAreTexts()
        {
            var document = Write(Fixture("temporizador"));

            var titles = document.Descendants("MultilingualText")
                .Where(text => (string)text.Attribute("CompositionName") == "Title")
                .Select(text => text.Descendants("Text").Single().Value);
            Assert.Equal(new[] { "Enclavamiento", "Retardo de 5 s", "Motor" }, titles);
            var comment = document.Descendants("MultilingualText").Single(text => (string)text.Attribute("CompositionName") == "Comment");
            Assert.Contains("retardo de 5 s", comment.Descendants("Text").Single().Value);
        }

        private static XDocument Normalized(XDocument document)
        {
            var copy = XDocument.Parse(document.ToString(SaveOptions.DisableFormatting));
            copy.DescendantNodes().OfType<XComment>().Remove();
            foreach (var text in copy.DescendantNodes().OfType<XText>().Where(text => string.IsNullOrWhiteSpace(text.Value)).ToList())
            {
                text.Remove();
            }
            return copy;
        }
    }
}
