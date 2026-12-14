using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Ladder;

namespace PlcMcp.Logix.Tests;

/// <summary>
/// TESIS-TASK-C5-TRADUCTORES: the neutral Ladder block as an AOI in L5X, without Studio 5000.
/// One test per instruction; the reference file of <c>References/</c> is this project's own.
/// </summary>
public class L5xLadderWriterTests
{
    private static readonly ILadderWriter Writer = new L5xLadderWriter();

    internal static LadderBlock Fixture(string name) =>
        ContractJson.Deserialize<LadderBlock>(File.ReadAllText(Path.Combine(
            LogixPlatformTests.RepoRoot(), "schemas", "fixtures", "ladder_block", "valid", name + ".json")));

    private static XDocument Write(LadderBlock block)
    {
        var result = Writer.Write(block);
        Assert.Empty(result.Errors);
        return XDocument.Parse(result.Text!);
    }

    private static List<string> Rungs(LadderBlock block) =>
        Write(block).Descendants("Rung").Select(rung => rung.Element("Text")!.Value).ToList();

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

    private static LadderCondition Contact(string instruction, string operand) => new() { Instruction = instruction, Operand = operand };

    private static LadderOutput Coil(string operand = "Y") => new() { Instruction = LadderInstructions.Coil, Operand = operand };

    private static string OnlyRung(List<LadderCondition> conditions, params LadderOutput[] outputs) =>
        Assert.Single(Rungs(OneNetwork(conditions, outputs)));

    // Scenario 1: start-stop with latch, against the own reference file.
    [Fact]
    public void Scenario1_StartStopMatchesTheReferenceFile()
    {
        var reference = XDocument.Load(Path.Combine(
            LogixPlatformTests.RepoRoot(), "servers", "logix", "PlcMcp.Logix.Tests", "References", "arranque_paro.L5X"));

        var written = Write(Fixture("arranque_paro"));

        Assert.True(XNode.DeepEquals(Normalized(reference), Normalized(written)), written.ToString());
    }

    // Scenario 2: a 5 s TON becomes a TIMER tag with the preset in milliseconds.
    [Fact]
    public void Scenario2_ATimerIsATimerTagWithThePresetInMilliseconds()
    {
        var document = Write(Fixture("temporizador"));

        var tag = document.Descendants("LocalTag").Single(local => (string?)local.Attribute("Name") == "Retardo");
        Assert.Equal("TIMER", (string?)tag.Attribute("DataType"));
        var preset = tag.Descendants("DataValueMember").Single(member => (string?)member.Attribute("Name") == "PRE");
        Assert.Equal("5000", (string?)preset.Attribute("Value"));
        var rungs = document.Descendants("Rung").Select(rung => rung.Element("Text")!.Value).ToList();
        Assert.Equal("XIC(Enclavado)TON(Retardo,?,?);", rungs[1]);
        Assert.Equal("XIC(Retardo.DN)OTE(Motor);", rungs[2]);
    }

    // Scenario 3: the same block twice gives the same bytes.
    [Theory]
    [InlineData("arranque_paro")]
    [InlineData("temporizador")]
    [InlineData("contador")]
    [InlineData("comparacion")]
    [InlineData("aritmetica")]
    [InlineData("ramas_anidadas")]
    public void Scenario3_TheTranslationIsDeterministicAndWellFormed(string fixture)
    {
        var first = Writer.Write(Fixture(fixture));
        var second = Writer.Write(Fixture(fixture));

        Assert.Empty(first.Errors);
        Assert.Equal(first.Text, second.Text);
        var document = XDocument.Parse(first.Text!);
        Assert.Equal("AddOnInstructionDefinition", (string?)document.Root!.Attribute("TargetType"));
        Assert.Equal(Fixture(fixture).Networks.Count, document.Descendants("Rung").Count());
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
        Assert.Equal(Platforms.Logix, error.Platform);
        Assert.Equal("Motor_Retardo", error.Location.Block);
        Assert.Equal(3, error.Location.Network);
        Assert.Contains("JMP", error.Message);
    }

    [Fact]
    public void TheParametersKeepTheOrderOfTheInterfaceAndTheWiredOnesAreRequired()
    {
        var parameters = Write(Fixture("contador")).Descendants("Parameter").ToList();

        Assert.Equal(
            new[] { "EnableIn", "EnableOut", "Sensor", "Reinicio", "Lote_Completo", "Piezas" },
            parameters.Select(parameter => (string?)parameter.Attribute("Name")));
        // Inputs and BOOL outputs are operands of the call. A numeric output is not (the agent
        // has no tag to wire it to): it stays visible and is read as <instance>.<name>.
        Assert.Equal(
            new[] { "true", "true", "true", "false" },
            parameters.Skip(2).Select(parameter => (string?)parameter.Attribute("Required")));
        Assert.All(parameters.Skip(2), parameter => Assert.Equal("true", (string?)parameter.Attribute("Visible")));
        Assert.Equal("INT", (string?)parameters[5].Attribute("DataType"));
        Assert.Equal("Output", (string?)parameters[5].Attribute("Usage"));
    }

    [Fact]
    public void ATimeVariableIsADintAndARealKeepsItsInitialValue()
    {
        var block = Fixture("comparacion");
        block.Interface.Statics.Add(new LadderVariable { Name = "Espera", Type = LadderTypes.Time });
        var tags = Write(block).Descendants("LocalTag").ToList();

        var wait = tags.Single(tag => (string?)tag.Attribute("Name") == "Espera");
        Assert.Equal("DINT", (string?)wait.Attribute("DataType"));
        var minimum = tags.Single(tag => (string?)tag.Attribute("Name") == "Minimo");
        Assert.Equal("REAL", (string?)minimum.Attribute("DataType"));
        Assert.Equal("20.0", (string?)minimum.Descendants("DataValue").Single().Attribute("Value"));
    }

    [Fact]
    public void NormallyOpenAndNormallyClosedContacts()
    {
        Assert.Equal("XIC(A)XIO(B)OTE(Y);", OnlyRung(
            [Contact(LadderInstructions.NormallyOpen, "A"), Contact(LadderInstructions.NormallyClosed, "B")], Coil()));
    }

    [Fact]
    public void ParallelBranchesNestTwoLevels()
    {
        Assert.Equal(
            "[XIC(Manual)[XIC(Local) ,XIC(Remoto) ] ,XIC(Auto) ]XIO(Falla)OTE(Permiso);",
            Assert.Single(Rungs(Fixture("ramas_anidadas"))));
    }

    [Fact]
    public void ANetworkWithoutConditionsIsOnlyItsOutput()
    {
        Assert.Equal("OTE(Y);", OnlyRung([], Coil()));
    }

    [Fact]
    public void SeveralOutputsGoInParallel()
    {
        Assert.Equal("XIC(A)[OTE(Y) ,OTL(Mem) ];", OnlyRung(
            [Contact(LadderInstructions.NormallyOpen, "A")],
            Coil(),
            new LadderOutput { Instruction = LadderInstructions.Set, Operand = "Mem" }));
    }

    [Theory]
    [InlineData(LadderInstructions.Coil, "OTE(Y);")]
    [InlineData(LadderInstructions.Set, "OTL(Y);")]
    [InlineData(LadderInstructions.Reset, "OTU(Y);")]
    public void CoilSetAndReset(string instruction, string expected)
    {
        Assert.Equal("XIC(A)" + expected, OnlyRung(
            [Contact(LadderInstructions.NormallyOpen, "A")], new LadderOutput { Instruction = instruction, Operand = "Y" }));
    }

    [Theory]
    [InlineData(LadderInstructions.RisingEdge, "XIC(A)ONS(Mem)OTE(Y);")]
    [InlineData(LadderInstructions.FallingEdge, "XIO(A)ONS(Mem)OTE(Y);")]
    public void EdgesUseAOneShotWithTheirMemoryBit(string instruction, string expected)
    {
        Assert.Equal(expected, OnlyRung(
            [new LadderCondition { Instruction = instruction, Operand = "A", Memory = "Mem" }], Coil()));
    }

    // Measured with Studio 5000 V38: EQU, NEQ, GRT, GEQ, LES and LEQ give RxCMP_E_AUDIT_INVALIDOPTYPE;
    // the comparisons are EQ, NE, GT, GE, LT and LE.
    [Theory]
    [InlineData(LadderInstructions.Eq, "EQ")]
    [InlineData(LadderInstructions.Ne, "NE")]
    [InlineData(LadderInstructions.Gt, "GT")]
    [InlineData(LadderInstructions.Ge, "GE")]
    [InlineData(LadderInstructions.Lt, "LT")]
    [InlineData(LadderInstructions.Le, "LE")]
    public void Comparisons(string instruction, string mnemonic)
    {
        Assert.Equal(mnemonic + "(Valor,10)OTE(Y);", OnlyRung(
            [new LadderCondition { Instruction = instruction, Left = "Valor", Right = "10" }], Coil()));
    }

    [Theory]
    [InlineData(LadderInstructions.Ton, "TON")]
    [InlineData(LadderInstructions.Tof, "TOF")]
    public void Timers(string instruction, string mnemonic)
    {
        var block = OneNetwork(
            [Contact(LadderInstructions.NormallyOpen, "A")],
            new LadderOutput { Instruction = instruction, Instance = "T1", PresetMs = 1500 });
        block.Networks.Add(new LadderNetwork
        {
            Title = "Lectura",
            Conditions = [Contact(LadderInstructions.NormallyOpen, "T1.Q"), new LadderCondition { Instruction = LadderInstructions.Ge, Left = "T1.ET", Right = "Espera" }],
            Outputs = [Coil()],
        });

        var document = Write(block);

        var rungs = document.Descendants("Rung").Select(rung => rung.Element("Text")!.Value).ToList();
        Assert.Equal($"XIC(A){mnemonic}(T1,?,?);", rungs[0]);
        Assert.Equal("XIC(T1.DN)GE(T1.ACC,Espera)OTE(Y);", rungs[1]);
        var timer = document.Descendants("LocalTag").Single(tag => (string?)tag.Attribute("Name") == "T1");
        Assert.Equal("1500", (string?)timer.Descendants("DataValueMember").Single(member => (string?)member.Attribute("Name") == "PRE").Attribute("Value"));
    }

    [Fact]
    public void ACountUpCarriesItsResetInABranchOfTheSameRung()
    {
        var rungs = Rungs(Fixture("contador"));

        Assert.Equal("[XIC(Sensor)CTU(Contador,?,?) ,XIC(Reinicio)RES(Contador) ];", rungs[0]);
        Assert.Equal("XIC(Contador.DN)OTE(Lote_Completo);", rungs[1]);
        Assert.Equal("MOVE(Contador.ACC,Piezas);", rungs[2]);
        var counter = Write(Fixture("contador")).Descendants("LocalTag").Single(tag => (string?)tag.Attribute("Name") == "Contador");
        Assert.Equal("COUNTER", (string?)counter.Attribute("DataType"));
        Assert.Equal("10", (string?)counter.Descendants("DataValueMember").Single(member => (string?)member.Attribute("Name") == "PRE").Attribute("Value"));
    }

    [Fact]
    public void ACountDownLoadsItsPresetAndItsOutputIsAComparisonWithZero()
    {
        var block = OneNetwork(
            [Contact(LadderInstructions.NormallyOpen, "A")],
            new LadderOutput { Instruction = LadderInstructions.Ctd, Instance = "C1", Preset = 5, Reset = "B" });
        block.Networks.Add(new LadderNetwork { Title = "Vacío", Conditions = [Contact(LadderInstructions.NormallyOpen, "C1.Q")], Outputs = [Coil()] });
        block.Networks.Add(new LadderNetwork { Title = "Quedan", Conditions = [Contact(LadderInstructions.NormallyClosed, "C1.Q")], Outputs = [Coil("Mem")] });

        var rungs = Rungs(block);

        Assert.Equal("[XIC(A)CTD(C1,?,?) ,XIC(B)MOVE(5,C1.ACC) ];", rungs[0]);
        Assert.Equal("LE(C1.ACC,0)OTE(Y);", rungs[1]);
        Assert.Equal("GT(C1.ACC,0)OTE(Mem);", rungs[2]);
    }

    [Theory]
    [InlineData(LadderInstructions.Add, "ADD")]
    [InlineData(LadderInstructions.Sub, "SUB")]
    [InlineData(LadderInstructions.Mul, "MUL")]
    [InlineData(LadderInstructions.Div, "DIV")]
    public void Arithmetic(string instruction, string mnemonic)
    {
        Assert.Equal($"XIC(A){mnemonic}(Valor,2,Resultado);", OnlyRung(
            [Contact(LadderInstructions.NormallyOpen, "A")],
            new LadderOutput { Instruction = instruction, In1 = "Valor", In2 = "2", Out = "Resultado" }));
    }

    // Measured with Studio 5000 V38: MOV gives RxCMP_E_AUDIT_OUTPUTS; the instruction is MOVE.
    [Fact]
    public void Move()
    {
        Assert.Equal("XIC(A)MOVE(Valor,Resultado);", OnlyRung(
            [Contact(LadderInstructions.NormallyOpen, "A")],
            new LadderOutput { Instruction = LadderInstructions.Move, In = "Valor", Out = "Resultado" }));
    }

    [Fact]
    public void TheTitleOfANetworkIsTheCommentOfItsRung()
    {
        var rung = Write(Fixture("temporizador")).Descendants("Rung").ElementAt(1);

        Assert.Equal("Retardo de 5 s", rung.Element("Comment")!.Value);
        Assert.Equal("1", (string?)rung.Attribute("Number"));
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
