using PlcMcp.Common.Contract;
using PlcMcp.Common.Ladder;

namespace PlcMcp.Common.Tests;

/// <summary>
/// TESIS-TASK-C4-REEMPLAZAR-RED: the block a single network is written against. In an FB or an
/// AOI it has the interface of the block; in an OB or a routine its operands are tags the server
/// cannot check, so only bit logic over plain tag names is accepted.
/// </summary>
public class LadderNetworksTests
{
    private static LadderNetwork Network(string contact, string coil, string instruction = LadderInstructions.Coil)
    {
        var network = new LadderNetwork { Title = "Permiso" };
        network.Conditions.Add(new LadderCondition { Instruction = LadderInstructions.NormallyOpen, Operand = contact });
        network.Outputs.Add(new LadderOutput { Instruction = instruction, Operand = coil });
        return network;
    }

    [Fact]
    public void GivenANetworkOverTags_WhenItsBlockIsBuilt_ThenReadTagsAreInputsAndWrittenTagsAreOutputs()
    {
        var network = Network("DI_001", "DO_000");
        var parallel = new LadderCondition { Instruction = LadderInstructions.Or, Branches = new() };
        parallel.Branches.Add(new() { new LadderCondition { Instruction = LadderInstructions.NormallyClosed, Operand = "DI_002" } });
        parallel.Branches.Add(new() { new LadderCondition { Instruction = LadderInstructions.NormallyOpen, Operand = "DO_000" } });
        network.Conditions.Add(parallel);

        var block = LadderNetworks.ForTags(network, out var reason);

        Assert.Null(reason);
        Assert.Equal(new[] { "DI_001", "DI_002" }, block!.Interface.Inputs.Select(variable => variable.Name));
        Assert.Equal(new[] { "DO_000" }, block.Interface.Outputs.Select(variable => variable.Name));
        Assert.All(block.Interface.Inputs.Concat(block.Interface.Outputs), variable => Assert.Equal(LadderTypes.Bool, variable.Type));
        Assert.Same(network, Assert.Single(block.Networks));
    }

    [Theory]
    [InlineData(LadderInstructions.Ton)]
    [InlineData(LadderInstructions.Ctu)]
    [InlineData(LadderInstructions.Move)]
    public void GivenAnInstructionThatNeedsVariablesOfTheBlock_WhenBuiltOverTags_ThenItIsRejectedWithItsName(string instruction)
    {
        var network = Network("DI_001", "DO_000", instruction);

        var block = LadderNetworks.ForTags(network, out var reason);

        Assert.Null(block);
        Assert.Contains(instruction, reason);
        Assert.Contains("contactos y bobinas", reason);
    }

    [Fact]
    public void GivenAComparisonOrAnEdge_WhenBuiltOverTags_ThenItIsRejected()
    {
        var network = Network("DI_001", "DO_000");
        network.Conditions.Add(new LadderCondition { Instruction = LadderInstructions.Gt, Left = "Nivel", Right = "10" });

        Assert.Null(LadderNetworks.ForTags(network, out var reason));
        Assert.Contains("GT", reason);
    }

    [Theory]
    [InlineData("Local:1:I.Data.0")]
    [InlineData("Motor.Marcha")]
    [InlineData("\"Tag con espacios\"")]
    public void GivenAnOperandThatIsNotAPlainTagName_WhenBuiltOverTags_ThenItIsRejectedWithTheOperand(string operand)
    {
        Assert.Null(LadderNetworks.ForTags(Network(operand, "DO_000"), out var reason));
        Assert.Contains(operand, reason);
    }

    [Fact]
    public void GivenTheInterfaceOfABlock_WhenTheBlockOfANetworkIsBuilt_ThenItHasThatInterfaceAndOnlyThatNetwork()
    {
        var existing = new LadderInterface();
        existing.Inputs.Add(new LadderVariable { Name = "Arranque", Type = LadderTypes.Bool });
        existing.Statics.Add(new LadderVariable { Name = "Retardo", Type = LadderTypes.Timer });
        var network = Network("Arranque", "Motor");

        var block = LadderNetworks.ForInterface("Motor_Retardo", existing, network);

        Assert.Equal("Motor_Retardo", block.Name);
        Assert.Same(existing, block.Interface);
        Assert.Same(network, Assert.Single(block.Networks));
    }

    // The interface in the neutral form is kept also when a network is outside the model: a
    // single network can still be written against it.
    [Fact]
    public void GivenABlockWithAnUnsupportedNetwork_WhenItIsAssembled_ThenItsNeutralInterfaceIsKept()
    {
        var symbols = new ReadSymbols(new[]
        {
            new ReadVariable(LadderSection.Input, "Arranque", "Bool", LadderTypes.Bool),
            new ReadVariable(LadderSection.Output, "Motor", "Bool", LadderTypes.Bool),
        });
        var result = new LadderReadResult { Name = "Motor" };
        result.Networks.Add(LadderReading.Converted(1, Network("Arranque", "Motor")));
        result.Networks.Add(LadderReading.Unsupported(2, "Llama a un bloque.", "<Call/>"));

        LadderReading.Assemble(result, symbols);

        Assert.Null(result.Block);
        Assert.Equal(new[] { "Arranque" }, result.NeutralInterface!.Inputs.Select(variable => variable.Name));
        Assert.Null(new LadderReadResult().NeutralInterface);
    }

    [Fact]
    public void TheMessagesOfReplaceNetworkAreInSpanishAndNameWhatTheEngineerNeeds()
    {
        var missing = Messages.NetworkNotInBlock("Motor_Retardo", 7, new[] { 1, 2, 3 });
        Assert.Contains("Motor_Retardo", missing);
        Assert.Contains("7", missing);
        Assert.Contains("1, 2, 3", missing);
        Assert.Contains("import_block", Messages.NetworkPresetNeedsBlock("Retardo"));
        Assert.Contains("Studio 5000", Messages.NetworkNotReplaced(Platforms.Logix, "Motor", 2));
        Assert.Contains("Ladder neutral", Messages.NetworkInterfaceOutside("Motor"));
    }
}
