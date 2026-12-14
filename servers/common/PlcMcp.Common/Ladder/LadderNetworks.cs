using PlcMcp.Common.Contract;

namespace PlcMcp.Common.Ladder;

/// <summary>
/// The block a single network is written against (<c>replace_network</c>). The writers of both
/// platforms translate whole blocks; to write one network they get a block with that network
/// only and the variables it may use.
/// </summary>
public static class LadderNetworks
{
    /// <summary>Name of the block a network over tags is written in; it never reaches a project.</summary>
    public const string TagsBlockName = "Red_Sobre_Tags";

    /// <summary>A block with the interface of an existing one and one network.</summary>
    public static LadderBlock ForInterface(string name, LadderInterface existing, LadderNetwork network)
    {
        var block = new LadderBlock { Name = name, Interface = existing };
        block.Networks.Add(network);
        return block;
    }

    /// <summary>
    /// A block for a network of an OB or of a routine: its operands are tags of the project,
    /// which the server cannot check. Only bit logic over plain tag names is accepted, because
    /// every other instruction needs a variable of the block (a timer, a memory bit) or the type
    /// of its operands. Returns null and the reason when the network does not fit.
    /// </summary>
    public static LadderBlock? ForTags(LadderNetwork network, out string? reason)
    {
        reason = null;
        var read = new List<string>();
        var written = new List<string>();
        foreach (var condition in LadderWalk.Leaves(network.Conditions))
        {
            if (!LadderInstructions.IsContact(condition.Instruction))
            {
                reason = Messages.NetworkOnlyBitLogic(condition.Instruction);
                return null;
            }
            read.Add(condition.Operand ?? "");
        }
        foreach (var output in network.Outputs)
        {
            if (!LadderInstructions.IsBit(output.Instruction))
            {
                reason = Messages.NetworkOnlyBitLogic(output.Instruction);
                return null;
            }
            written.Add(output.Operand ?? "");
        }
        var wrong = read.Concat(written).FirstOrDefault(operand => !ReadSymbols.IsName(operand));
        if (wrong != null)
        {
            reason = Messages.NetworkTagName(wrong);
            return null;
        }
        var block = new LadderBlock { Name = TagsBlockName };
        foreach (var name in written.Distinct(StringComparer.OrdinalIgnoreCase))
        {
            block.Interface.Outputs.Add(new LadderVariable { Name = name, Type = LadderTypes.Bool });
        }
        foreach (var name in read.Distinct(StringComparer.OrdinalIgnoreCase))
        {
            if (!written.Contains(name, StringComparer.OrdinalIgnoreCase))
            {
                block.Interface.Inputs.Add(new LadderVariable { Name = name, Type = LadderTypes.Bool });
            }
        }
        block.Networks.Add(network);
        return block;
    }

    /// <summary>
    /// The errors of writing the single network of such a block, located at the network that was
    /// asked for in the block of the project.
    /// </summary>
    public static List<PlcError> Relocate(IEnumerable<PlcError> errors, string block, int index)
    {
        var relocated = errors.ToList();
        foreach (var error in relocated)
        {
            error.Location = new PlcErrorLocation { Block = block, Network = index };
        }
        return relocated;
    }
}
