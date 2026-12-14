using System.Globalization;
using PlcMcp.Common.Contract;

namespace PlcMcp.Common.Ladder;

/// <summary>The section of the interface a variable belongs to.</summary>
public enum LadderSection
{
    Input,
    Output,
    Static,
}

/// <summary>One declared variable with its section.</summary>
public sealed class LadderVariableInfo
{
    public LadderVariableInfo(LadderVariable variable, LadderSection section)
    {
        Variable = variable;
        Section = section;
    }

    public LadderVariable Variable { get; }

    public LadderSection Section { get; }

    public string Name => Variable.Name;

    public string Type => Variable.Type;
}

/// <summary>
/// An operand as written in a block, resolved against the interface: a variable, a member of a
/// timer or counter (<c>Retardo.Q</c>) or a numeric literal.
/// </summary>
public sealed class LadderOperand
{
    internal LadderOperand(string text, string name, string? member, string? type, LadderVariableInfo? variable, bool isLiteral)
    {
        Text = text;
        Name = name;
        Member = member;
        Type = type;
        Variable = variable;
        IsLiteral = isLiteral;
    }

    public string Text { get; }

    /// <summary>Name of the variable as declared; the text itself for a literal.</summary>
    public string Name { get; }

    /// <summary>Upper-case member (Q, ET, CV), or null.</summary>
    public string? Member { get; }

    /// <summary>Type of the operand; null for a literal and for anything not declared.</summary>
    public string? Type { get; }

    public LadderVariableInfo? Variable { get; }

    public bool IsLiteral { get; }

    public bool IsDecimalLiteral => IsLiteral && Text.IndexOf('.') >= 0;
}

/// <summary>
/// The variables of a neutral Ladder block and what the writers need to know about its
/// operands. Names are looked up without regard to case, as both platforms do.
/// </summary>
public sealed class LadderSymbols
{
    private readonly Dictionary<string, LadderVariableInfo> _byName = new(StringComparer.OrdinalIgnoreCase);
    private readonly Dictionary<string, string> _instanceKinds = new(StringComparer.OrdinalIgnoreCase);

    public LadderSymbols(LadderBlock block)
    {
        Add(block.Interface.Inputs, LadderSection.Input);
        Add(block.Interface.Outputs, LadderSection.Output);
        Add(block.Interface.Statics, LadderSection.Static);
        foreach (var network in block.Networks)
        {
            foreach (var output in network.Outputs)
            {
                if (output.Instance != null && !_instanceKinds.ContainsKey(output.Instance))
                {
                    _instanceKinds[output.Instance] = output.Instruction;
                }
            }
        }
    }

    public LadderVariableInfo? Find(string name) => _byName.TryGetValue(name, out var found) ? found : null;

    /// <summary>The instruction (TON, TOF, CTU, CTD) that uses a timer or counter variable, or null.</summary>
    public string? InstanceKind(string name) => _instanceKinds.TryGetValue(name, out var kind) ? kind : null;

    public LadderOperand Resolve(string text)
    {
        if (IsLiteralText(text))
        {
            return new LadderOperand(text, text, null, null, null, true);
        }
        var dot = text.IndexOf('.');
        var name = dot < 0 ? text : text.Substring(0, dot);
        var member = dot < 0 ? null : text.Substring(dot + 1).ToUpperInvariant();
        var variable = Find(name);
        if (variable == null)
        {
            return new LadderOperand(text, name, member, null, null, false);
        }
        return new LadderOperand(text, variable.Name, member, member == null ? variable.Type : MemberType(variable.Type, member), variable, false);
    }

    /// <summary>
    /// The numeric type of an instruction: that of its variables, with INT widened to DINT when
    /// both appear. Null when no operand is a numeric variable.
    /// </summary>
    public string? NumericType(IEnumerable<string> operands)
    {
        string? found = null;
        foreach (var text in operands)
        {
            var type = Resolve(text).Type;
            if (type is not (LadderTypes.Int or LadderTypes.DInt or LadderTypes.Real or LadderTypes.Time))
            {
                continue;
            }
            if (found == null || (found == LadderTypes.Int && type == LadderTypes.DInt))
            {
                found = type;
            }
        }
        return found;
    }

    private static string? MemberType(string type, string member) => (type, member) switch
    {
        (LadderTypes.Timer, "Q") => LadderTypes.Bool,
        (LadderTypes.Timer, "ET") => LadderTypes.Time,
        (LadderTypes.Counter, "Q") => LadderTypes.Bool,
        (LadderTypes.Counter, "CV") => LadderTypes.Int,
        _ => null,
    };

    private static bool IsLiteralText(string text) =>
        text.Length > 0
        && (char.IsDigit(text[0]) || text[0] == '-')
        && double.TryParse(text, NumberStyles.AllowLeadingSign | NumberStyles.AllowDecimalPoint, CultureInfo.InvariantCulture, out _);

    private void Add(IEnumerable<LadderVariable> variables, LadderSection section)
    {
        foreach (var variable in variables)
        {
            if (!_byName.ContainsKey(variable.Name))
            {
                _byName[variable.Name] = new LadderVariableInfo(variable, section);
            }
        }
    }
}

/// <summary>Walks of the series/parallel tree of a network.</summary>
public static class LadderWalk
{
    /// <summary>Every contact, edge and comparison of a series, in order, descending into branches.</summary>
    public static IEnumerable<LadderCondition> Leaves(IEnumerable<LadderCondition> conditions)
    {
        foreach (var condition in conditions)
        {
            if (condition.Instruction == LadderInstructions.Or)
            {
                foreach (var branch in condition.Branches ?? new List<List<LadderCondition>>())
                {
                    foreach (var leaf in Leaves(branch))
                    {
                        yield return leaf;
                    }
                }
            }
            else
            {
                yield return condition;
            }
        }
    }
}

/// <summary>The file a writer produced, or the errors that prevented it.</summary>
public sealed class LadderWriteResult
{
    public LadderWriteResult(string? text, List<PlcError> errors)
    {
        Text = text;
        Errors = errors;
    }

    /// <summary>The exchange file (SimaticML or L5X); null when there are errors.</summary>
    public string? Text { get; }

    public List<PlcError> Errors { get; }
}

/// <summary>
/// Translates a neutral Ladder block to the exchange format of one manufacturer, deterministically.
/// What the platform cannot represent comes back as an error that names it; it is never left out.
/// </summary>
public interface ILadderWriter
{
    LadderWriteResult Write(LadderBlock block);
}

/// <summary>Raised inside a writer for something the platform cannot represent.</summary>
public sealed class LadderNotRepresentableException : Exception
{
    public LadderNotRepresentableException(int network, string message)
        : base(message)
    {
        Network = network;
    }

    /// <summary>1-based network of the block.</summary>
    public int Network { get; }
}

/// <summary>Common checks and errors of the writers.</summary>
public static class LadderWriting
{
    /// <summary>Runs a writer body and turns what it cannot represent into a <see cref="PlcError"/>.</summary>
    public static LadderWriteResult Run(string platform, LadderBlock block, Func<string> write)
    {
        try
        {
            return new LadderWriteResult(write(), new List<PlcError>());
        }
        catch (LadderNotRepresentableException error)
        {
            var failed = new PlcError
            {
                Platform = platform,
                Location = new PlcErrorLocation { Block = block.Name, Network = error.Network },
                Kind = PlcErrorKind.Syntax,
                Message = error.Message,
            };
            return new LadderWriteResult(null, new List<PlcError> { failed });
        }
    }

    public static LadderNotRepresentableException UnknownInstruction(string platform, int network, string instruction) =>
        new(network, Messages.LadderInstructionNotRepresentable(platform, network, instruction));

    public static LadderNotRepresentableException MissingField(string platform, int network, string instruction, string field) =>
        new(network, Messages.LadderMissingField(platform, network, instruction, field));

    public static LadderNotRepresentableException UnknownOperand(string platform, int network, string operand) =>
        new(network, Messages.LadderUnknownOperand(platform, network, operand));

    /// <summary>The value of a required field of an instruction.</summary>
    public static T Required<T>(string platform, int network, string instruction, string field, T? value)
        where T : class =>
        value ?? throw MissingField(platform, network, instruction, field);
}
