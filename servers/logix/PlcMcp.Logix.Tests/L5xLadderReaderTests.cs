using System.Xml.Linq;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Ladder;

namespace PlcMcp.Logix.Tests;

/// <summary>
/// TESIS-TASK-C2-LECTORES: the reader of L5X turns the rungs of an AOI or a routine into neutral
/// Ladder networks. It is a pure function over text: no Studio 5000 is needed. A rung outside the
/// model comes back unsupported with its reason and its text; it is never approximated.
/// </summary>
public class L5xLadderReaderTests
{
    public static IEnumerable<object[]> Fixtures() => Directory
        .GetFiles(Path.Combine(LogixPlatformTests.RepoRoot(), "schemas", "fixtures", "ladder_block", "valid"), "*.json")
        .Select(file => new object[] { Path.GetFileNameWithoutExtension(file) });

    private static string Feasibility(string folder, string file) => File.ReadAllText(Path.Combine(
        LogixPlatformTests.RepoRoot(), "servers", "logix", "PlcMcp.Logix.Tests", "Feasibility", folder, file));

    private static XElement Aoi(string l5x, string? name = null) => XDocument.Parse(l5x)
        .Descendants("AddOnInstructionDefinition").First(aoi => name == null || (string?)aoi.Attribute("Name") == name);

    /// <summary>An own AOI with BOOL A, B, C, an INT N and the given rungs.</summary>
    private static XElement OwnAoi(params string[] rungs) => new("AddOnInstructionDefinition", new XAttribute("Name", "Prueba"),
        new XElement("Parameters",
            new[] { "A", "B" }.Select(name => new XElement("Parameter", new XAttribute("Name", name), new XAttribute("DataType", "BOOL"), new XAttribute("Usage", "Input"))),
            new XElement("Parameter", new XAttribute("Name", "C"), new XAttribute("DataType", "BOOL"), new XAttribute("Usage", "Output"))),
        new XElement("LocalTags",
            new XElement("LocalTag", new XAttribute("Name", "N"), new XAttribute("DataType", "INT")),
            new XElement("LocalTag", new XAttribute("Name", "M"), new XAttribute("DataType", "BOOL"))),
        new XElement("Routines", new XElement("Routine", new XAttribute("Name", "Logic"), new XAttribute("Type", "RLL"),
            new XElement("RLLContent", rungs.Select((text, index) => new XElement("Rung", new XAttribute("Number", index), new XElement("Text", text)))))));

    private static string Json(object value) => ContractJson.Serialize(value);

    // Scenario 1: every valid fixture, written by the writer of C5 and read back, is the same block.
    [Theory]
    [MemberData(nameof(Fixtures))]
    public void Scenario1_EveryFixtureSurvivesTheRoundTrip(string fixture)
    {
        var original = L5xLadderWriterTests.Fixture(fixture);
        var written = new L5xLadderWriter().Write(original);
        Assert.Empty(written.Errors);

        var read = L5xLadderReader.ReadAoi(Aoi(written.Text!));

        Assert.All(read.Networks, network => Assert.Equal(NetworkStatus.Converted, network.Status));
        Assert.Equal(Enumerable.Range(0, original.Networks.Count), read.Networks.Select(network => network.Index));
        Assert.NotNull(read.Block);
        // Logix has no TIME type: the writer declares those variables as DINT (milliseconds), and
        // that is what comes back. It is the only difference of the round trip.
        // An initial value of zero or false is the default and is not kept (see ReadSymbols.IsDefault).
        foreach (var variable in original.Interface.Inputs.Concat(original.Interface.Outputs).Concat(original.Interface.Statics))
        {
            variable.Type = variable.Type == LadderTypes.Time ? LadderTypes.DInt : variable.Type;
            variable.Initial = ReadSymbols.IsDefault(variable.Initial) ? null : variable.Initial;
        }
        Assert.Equal(Json(original), Json(read.Block!));
    }

    // Scenario 2: the AOI the author drew in the editor.
    [Fact]
    public void Scenario2_TheHandmadeAoiIsReadRungByRung()
    {
        var read = L5xLadderReader.ReadAoi(Aoi(Feasibility("handmade", "AddOnInstructionDefinitions.L5X"), "ON_OFF_AOI"));

        Assert.Equal("ON_OFF_AOI", read.Name);
        Assert.Equal(new[] { "ON:BOOL", "OFF:BOOL" }, read.Interface!.Inputs.Select(variable => variable.Name + ":" + variable.Type));
        Assert.Equal(2, read.Networks.Count);
        var latch = read.Networks[0];
        Assert.Equal(NetworkStatus.Converted, latch.Status);
        Assert.Equal(
            "{\"title\":\"\",\"conditions\":[{\"instruction\":\"OR\",\"branches\":[[{\"instruction\":\"NO\",\"operand\":\"ON\"}],[{\"instruction\":\"NO\",\"operand\":\"OUT\"}]]},"
            + "{\"instruction\":\"NO\",\"operand\":\"OFF\"}],\"outputs\":[{\"instruction\":\"COIL\",\"operand\":\"OUT\"}]}",
            Json(latch.Network!));
        // The author's counter has no reset branch: the neutral CTU requires one.
        var counter = read.Networks[1];
        Assert.Equal(NetworkStatus.Unsupported, counter.Status);
        Assert.Contains("CTU", counter.Reason);
        Assert.Equal("XIC(OUT)CTU(CTU1,?,?);", counter.Source);
        Assert.Null(read.Block);
    }

    [Fact]
    public void Scenario2_ACallToAnAoiInAHandmadeRoutineIsUnsupportedWithItsText()
    {
        var routine = XDocument.Parse(Feasibility("handmade", "Programs.L5X")).Descendants("Routine")
            .Single(candidate => (string?)candidate.Attribute("Name") == "MainRoutine");

        var read = L5xLadderReader.ReadRoutine(routine);

        var rung = Assert.Single(read.Networks);
        Assert.Equal(NetworkStatus.Unsupported, rung.Status);
        Assert.Contains("ON_OFF_AOI", rung.Reason);
        Assert.Equal("ON_OFF_AOI(AOI1,CONTROL.ON,CONTROL.OFF,CONTROL.OUT);", rung.Source);
        Assert.Null(read.Block);
        Assert.Null(read.Interface);
    }

    // What Studio 5000 gives back for an AOI the product imported: spaces inside the branches.
    [Fact]
    public void TheTextStudio5000ExportsIsReadLikeTheTextTheWriterProduces()
    {
        var read = L5xLadderReader.ReadAoi(Aoi(Feasibility("exported", "Motor_AOI.L5X"), "Motor_AOI"));

        Assert.All(read.Networks, network => Assert.Equal(NetworkStatus.Converted, network.Status));
        Assert.NotNull(read.Block);
        var timer = read.Block!.Networks[1].Outputs.Single();
        Assert.Equal((LadderInstructions.Ton, "Retardo", 5000), (timer.Instruction, timer.Instance, timer.PresetMs));
        Assert.Equal("Retardo.Q", read.Block.Networks[2].Conditions.Single().Operand);
    }

    // The same block goes through the verifier of mcp-dominio (servers/dominio/tests/test_read_blocks.py).
    [Fact]
    public void Scenario2_TheBlockReadFromTheExportIsTheOneTheVerifierChecks()
    {
        var expected = ContractJson.Deserialize<LadderBlock>(Feasibility("exported", "Motor_AOI.ladder.json"));

        var read = L5xLadderReader.ReadAoi(Aoi(Feasibility("exported", "Motor_AOI.L5X"), "Motor_AOI"));

        Assert.Equal(Json(expected), Json(read.Block!));
    }

    // Scenario 3: an instruction outside the model does not stop the other rungs.
    [Fact]
    public void Scenario3_AnInstructionOutsideTheModelIsUnsupportedAndTheRestIsConverted()
    {
        var read = L5xLadderReader.ReadAoi(OwnAoi("XIC(A)OTE(C);", "XIC(A)CPT(N,N+1);", "XIO(B)OTL(C);"));

        Assert.Equal(new[] { NetworkStatus.Converted, NetworkStatus.Unsupported, NetworkStatus.Converted }, read.Networks.Select(network => network.Status));
        Assert.Contains("CPT", read.Networks[1].Reason);
        Assert.Equal("XIC(A)CPT(N,N+1);", read.Networks[1].Source);
        Assert.Null(read.Networks[1].Network);
        Assert.Equal(LadderInstructions.Set, read.Networks[2].Network!.Outputs.Single().Instruction);
        Assert.Null(read.Block);
    }

    // Scenario 4: what the reader cannot interpret exactly is never turned into similar logic.
    [Theory]
    [InlineData("[XIC(A),[XIC(B),[XIC(M),XIC(C)]]]OTE(C);", "niveles")]
    [InlineData("ONS(M)OTE(C);", "ONS")]
    [InlineData("OTE(C)XIC(A)OTL(M);", "salida")]
    [InlineData("XIC(A)[OTE(C),XIC(B)OTE(M)];", "salida")]
    [InlineData("XIC(Lista[2])OTE(C);", "Lista[2]")]
    [InlineData("XIC(Otro)OTE(C);", "Otro")]
    [InlineData("XIC(N)OTE(C);", "N")]
    [InlineData("XIC(A)TON(M,?,?);", "M")]
    [InlineData("XIC(A)OTE(C)", "punto y coma")]
    [InlineData("XIC(A OTE(C);", "paréntesis")]
    [InlineData("[XIC(A),]OTE(C);", "rama vacía")]
    public void Scenario4_ARungTheReaderCannotInterpretIsUnsupportedNeverApproximated(string text, string reason)
    {
        var read = L5xLadderReader.ReadAoi(OwnAoi(text));

        var rung = Assert.Single(read.Networks);
        Assert.Equal(NetworkStatus.Unsupported, rung.Status);
        Assert.Contains(reason, rung.Reason);
        Assert.Equal(text, rung.Source);
        Assert.Null(rung.Network);
        Assert.Null(read.Block);
    }

    [Theory]
    [InlineData("[XIC(A) ,XIC(C) ]XIO(B)OTE(C);")]
    [InlineData(" [ XIC( A ) , XIC(C) ] XIO(B) OTE(C) ; ")]
    public void SpacesAreNotPartOfTheLogic(string text)
    {
        var read = L5xLadderReader.ReadAoi(OwnAoi(text));

        Assert.Equal(NetworkStatus.Converted, read.Networks.Single().Status);
        Assert.Equal(2, read.Networks[0].Network!.Conditions[0].Branches!.Count);
        Assert.Equal(LadderInstructions.NormallyClosed, read.Networks[0].Network!.Conditions[1].Instruction);
    }

    [Fact]
    public void ARungWithOnlyNopIsEmptyAndAnEmptyRoutineHasNoNetworks()
    {
        var read = L5xLadderReader.ReadAoi(OwnAoi("NOP();", "XIC(A)OTE(C);"));

        Assert.Equal(new[] { NetworkStatus.Empty, NetworkStatus.Converted }, read.Networks.Select(network => network.Status));
        // The block keeps the networks that have logic.
        Assert.Single(read.Block!.Networks);
        Assert.Empty(L5xLadderReader.ReadAoi(OwnAoi()).Networks);
    }

    // A routine that is not Ladder is one unsupported entry with its text.
    [Fact]
    public void ARoutineInStructuredTextIsOneUnsupportedEntryWithItsLines()
    {
        var routine = XDocument.Parse(Feasibility("exported", "Escalar_ST.L5X")).Descendants("Routine")
            .Single(candidate => (string?)candidate.Attribute("Name") == "Escalar_ST");

        var read = L5xLadderReader.ReadRoutine(routine);

        var entry = Assert.Single(read.Networks);
        Assert.Equal(NetworkStatus.Unsupported, entry.Status);
        Assert.Contains("ST", entry.Reason);
        Assert.StartsWith("IF Crudo < 0 THEN\n", entry.Source);
        Assert.EndsWith("END_IF;", entry.Source);
        Assert.Null(read.Block);
    }

    // A routine works on tags of the controller or of its program: there is no interface to
    // check them against, so plain tag names are accepted and no whole block is built.
    [Fact]
    public void ARungOfARoutineOverPlainTagsIsConvertedWithoutAWholeBlock()
    {
        var routine = new XElement("Routine", new XAttribute("Name", "MainRoutine"), new XAttribute("Type", "RLL"),
            new XElement("RLLContent",
                new XElement("Rung", new XAttribute("Number", 0), new XElement("Comment", "Marcha del motor"), new XElement("Text", "[XIC(Marcha),XIC(Motor)]XIO(Paro)OTE(Motor);")),
                new XElement("Rung", new XAttribute("Number", 1), new XElement("Text", "XIC(Temporizador.DN)OTE(Listo);")),
                new XElement("Rung", new XAttribute("Number", 2), new XElement("Text", "XIC(Marcha)TON(Temporizador,?,?);"))));

        var read = L5xLadderReader.ReadRoutine(routine);

        Assert.Equal("MainRoutine", read.Name);
        Assert.Equal(NetworkStatus.Converted, read.Networks[0].Status);
        Assert.Equal("Marcha del motor", read.Networks[0].Network!.Title);
        Assert.Equal("Motor", read.Networks[0].Network!.Outputs.Single().Operand);
        // Without the tag the reader does not know what Temporizador is, nor its preset.
        Assert.Equal(NetworkStatus.Unsupported, read.Networks[1].Status);
        Assert.Equal(NetworkStatus.Unsupported, read.Networks[2].Status);
        Assert.Null(read.Block);
    }

    [Fact]
    public void AVariableOfATypeOutsideTheModelMakesItsRungsUnsupportedAndLeavesNoBlock()
    {
        var aoi = OwnAoi("XIC(A)OTE(C);", "XIC(Datos.Listo)OTE(C);");
        aoi.Element("LocalTags")!.Add(new XElement("LocalTag", new XAttribute("Name", "Datos"), new XAttribute("DataType", "ON_OFF")));

        var read = L5xLadderReader.ReadAoi(aoi);

        Assert.Equal(new[] { NetworkStatus.Converted, NetworkStatus.Unsupported }, read.Networks.Select(network => network.Status));
        Assert.Contains("Datos.Listo", read.Networks[1].Reason);
        // The interface is returned as the platform names it, and no neutral block is built.
        Assert.Contains(read.Interface!.Statics, variable => variable.Name == "Datos" && variable.Type == "ON_OFF");
        Assert.Null(read.Block);
    }
}
