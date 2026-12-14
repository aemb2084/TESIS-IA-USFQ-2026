using PlcMcp.Common.Contract;
using PlcMcp.Common.Ladder;

namespace PlcMcp.Common.Tests;

/// <summary>
/// TESIS-TASK-C5-TRADUCTORES: the reading of the neutral Ladder block that both writers share
/// (symbols, operands, instances and the walk of the series/parallel tree).
/// </summary>
public class LadderSymbolsTests
{
    internal static LadderBlock Fixture(string name) =>
        ContractJson.Deserialize<LadderBlock>(File.ReadAllText(Path.Combine(
            RepoRoot(), "schemas", "fixtures", "ladder_block", "valid", name + ".json")));

    [Fact]
    public void AVariableIsFoundWithItsTypeAndSectionWithoutRegardToCase()
    {
        var symbols = new LadderSymbols(Fixture("temporizador"));

        var variable = symbols.Find("arranque");

        Assert.NotNull(variable);
        Assert.Equal("Arranque", variable!.Name);
        Assert.Equal(LadderTypes.Bool, variable.Type);
        Assert.Equal(LadderSection.Input, variable.Section);
        Assert.Equal(LadderSection.Static, symbols.Find("Retardo")!.Section);
        Assert.Null(symbols.Find("NoExiste"));
    }

    [Theory]
    [InlineData("Enclavado", "Enclavado", null, LadderTypes.Bool)]
    [InlineData("Retardo.Q", "Retardo", "Q", LadderTypes.Bool)]
    [InlineData("Retardo.ET", "Retardo", "ET", LadderTypes.Time)]
    public void AnOperandIsResolvedToItsVariableItsMemberAndItsType(string text, string name, string? member, string type)
    {
        var operand = new LadderSymbols(Fixture("temporizador")).Resolve(text);

        Assert.False(operand.IsLiteral);
        Assert.Equal(name, operand.Name);
        Assert.Equal(member, operand.Member);
        Assert.Equal(type, operand.Type);
    }

    [Fact]
    public void TheCountOfACounterIsAnInt()
    {
        var operand = new LadderSymbols(Fixture("contador")).Resolve("Contador.CV");

        Assert.Equal(LadderTypes.Int, operand.Type);
    }

    [Theory]
    [InlineData("10", false)]
    [InlineData("-3", false)]
    [InlineData("2.5", true)]
    public void ALiteralIsRecognisedWithItsKind(string text, bool isDecimal)
    {
        var operand = new LadderSymbols(Fixture("contador")).Resolve(text);

        Assert.True(operand.IsLiteral);
        Assert.Equal(isDecimal, operand.IsDecimalLiteral);
        Assert.Null(operand.Type);
    }

    [Fact]
    public void AnInstanceKnowsTheInstructionThatUsesIt()
    {
        Assert.Equal(LadderInstructions.Ton, new LadderSymbols(Fixture("temporizador")).InstanceKind("Retardo"));
        Assert.Equal(LadderInstructions.Ctu, new LadderSymbols(Fixture("contador")).InstanceKind("Contador"));
        Assert.Null(new LadderSymbols(Fixture("contador")).InstanceKind("Sensor"));
    }

    [Theory]
    [InlineData(new[] { "Total", "Cantidad" }, LadderTypes.DInt)]
    [InlineData(new[] { "Pulsos", "1" }, LadderTypes.DInt)]
    public void TheNumericTypeOfAnInstructionIsThatOfItsVariables(string[] operands, string expected)
    {
        Assert.Equal(expected, new LadderSymbols(Fixture("aritmetica")).NumericType(operands));
    }

    [Fact]
    public void TheNumericTypeWidensIntToDIntAndKeepsRealAndTime()
    {
        var block = Fixture("contador");
        block.Interface.Statics.Add(new LadderVariable { Name = "Grande", Type = LadderTypes.DInt });
        var symbols = new LadderSymbols(block);

        Assert.Equal(LadderTypes.Int, symbols.NumericType(new[] { "Contador.CV", "Piezas" }));
        Assert.Equal(LadderTypes.DInt, symbols.NumericType(new[] { "Piezas", "Grande" }));
        Assert.Equal(LadderTypes.Real, new LadderSymbols(Fixture("comparacion")).NumericType(new[] { "Nivel", "20" }));
        Assert.Equal(LadderTypes.Time, new LadderSymbols(Fixture("temporizador")).NumericType(new[] { "Retardo.ET", "1000" }));
    }

    [Fact]
    public void TheWalkVisitsEveryLeafConditionOfNestedBranchesInOrder()
    {
        var network = Fixture("ramas_anidadas").Networks[0];

        var operands = LadderWalk.Leaves(network.Conditions).Select(condition => condition.Operand).ToList();

        Assert.Equal(new[] { "Manual", "Local", "Remoto", "Auto", "Falla" }, operands);
    }

    internal static string RepoRoot()
    {
        var folder = new DirectoryInfo(AppContext.BaseDirectory);
        while (folder != null && !File.Exists(Path.Combine(folder.FullName, "PlcMcp.slnx")))
        {
            folder = folder.Parent;
        }
        return folder?.FullName ?? throw new InvalidOperationException("PlcMcp.slnx not found");
    }
}
