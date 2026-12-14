using System.Globalization;
using System.Text.Json;
using System.Text.RegularExpressions;
using PlcMcp.Common.Contract;

namespace PlcMcp.Common.Ladder;

/// <summary>
/// What a reader found in one block: its interface as the platform names it, every network with
/// its status and, when everything fits the neutral Ladder, the whole block.
/// </summary>
public sealed class LadderReadResult
{
    public string Name { get; set; } = "";

    public string Description { get; set; } = "";

    /// <summary>As the platform names it: LAD, SCL, RLL, ST…</summary>
    public string Language { get; set; } = "";

    /// <summary>null for a block that has none (a routine of Logix).</summary>
    public BlockInterface? Interface { get; set; }

    public List<ExportedNetwork> Networks { get; } = new();

    /// <summary>The whole block; null unless every network with logic was converted.</summary>
    public LadderBlock? Block { get; set; }

    /// <summary>
    /// The interface in the neutral form, also when some network is outside the model; null when
    /// the block has no interface or a variable does not fit. A single network is written
    /// against it.
    /// </summary>
    public LadderInterface? NeutralInterface { get; set; }
}

/// <summary>Raised inside a reader for a network the neutral Ladder cannot hold exactly.</summary>
public sealed class LadderNotConvertibleException : Exception
{
    public LadderNotConvertibleException(string reason)
        : base(reason)
    {
    }
}

/// <summary>One variable a reader found, with its neutral type when it has one.</summary>
public sealed class ReadVariable
{
    public ReadVariable(LadderSection section, string name, string platformType, string? neutralType, JsonElement? initial = null)
    {
        Section = section;
        Name = name;
        PlatformType = platformType;
        NeutralType = neutralType;
        Initial = initial;
    }

    public LadderSection Section { get; }

    public string Name { get; }

    public string PlatformType { get; }

    /// <summary>null when the type is outside the neutral Ladder (a user type, an array…).</summary>
    public string? NeutralType { get; }

    public JsonElement? Initial { get; }
}

/// <summary>What an instruction expects of an operand.</summary>
public enum OperandUse
{
    Bool,
    Numeric,
}

/// <summary>
/// The variables a reader checks operands against. A block with an interface (FB, FC, AOI) is
/// strict: every operand is a declared variable of a neutral type, a member of a timer or
/// counter, or a literal. A block without one (OB, routine) works on tags the reader does not
/// know: plain names are accepted and no whole block is built.
/// </summary>
public sealed class ReadSymbols
{
    private static readonly Regex NamePattern = new("^[A-Za-z_][A-Za-z0-9_]{0,39}$", RegexOptions.CultureInvariant);

    private readonly Dictionary<string, ReadVariable> _byName = new(StringComparer.OrdinalIgnoreCase);
    private readonly List<ReadVariable> _variables;

    public ReadSymbols(IEnumerable<ReadVariable>? variables)
    {
        Open = variables == null;
        _variables = variables?.ToList() ?? new List<ReadVariable>();
        foreach (var variable in _variables)
        {
            if (!_byName.ContainsKey(variable.Name))
            {
                _byName[variable.Name] = variable;
            }
        }
    }

    /// <summary>True for a block without interface: operands are tags the reader cannot check.</summary>
    public bool Open { get; }

    public static bool IsName(string text) => NamePattern.IsMatch(text);

    public static bool IsLiteral(string text) =>
        text.Length > 0
        && (char.IsDigit(text[0]) || text[0] == '-')
        && double.TryParse(text, NumberStyles.AllowLeadingSign | NumberStyles.AllowDecimalPoint, CultureInfo.InvariantCulture, out _);

    public ReadVariable? Find(string name) => _byName.TryGetValue(name, out var found) ? found : null;

    /// <summary>The interface as the platform names it; null for an open block.</summary>
    public BlockInterface? Loose()
    {
        if (Open)
        {
            return null;
        }
        var result = new BlockInterface();
        foreach (var variable in _variables)
        {
            Section(result.Inputs, result.Outputs, result.Statics, variable.Section)
                .Add(new InterfaceVariable { Name = variable.Name, Type = variable.PlatformType });
        }
        return result;
    }

    /// <summary>The neutral interface; null when a name or a type does not fit the model.</summary>
    public LadderInterface? Neutral()
    {
        if (Open || _variables.Any(variable => variable.NeutralType == null || !IsName(variable.Name)))
        {
            return null;
        }
        var result = new LadderInterface();
        foreach (var variable in _variables)
        {
            var timerOrCounter = variable.NeutralType is LadderTypes.Timer or LadderTypes.Counter;
            if (variable.Section != LadderSection.Static && timerOrCounter)
            {
                return null;
            }
            Section(result.Inputs, result.Outputs, result.Statics, variable.Section)
                .Add(new LadderVariable { Name = variable.Name, Type = variable.NeutralType!, Initial = timerOrCounter || IsDefault(variable.Initial) ? null : variable.Initial });
        }
        return result;
    }

    /// <summary>
    /// Checks an operand already written in the neutral form (<c>Name</c>, <c>Name.Q</c>, a
    /// literal) and returns it with the declared spelling of its variable.
    /// </summary>
    public string Operand(string text, OperandUse use)
    {
        if (IsLiteral(text))
        {
            return use == OperandUse.Numeric ? text : throw Outside(text);
        }
        var dot = text.IndexOf('.');
        var name = dot < 0 ? text : text.Substring(0, dot);
        var member = dot < 0 ? null : text.Substring(dot + 1);
        if (Open)
        {
            return member == null && IsName(name) ? text : throw Outside(text);
        }
        var variable = Find(name);
        var type = variable?.NeutralType;
        if (variable == null || type == null)
        {
            throw Outside(text);
        }
        var found = member == null ? type : (type, member) switch
        {
            (LadderTypes.Timer, "Q") => LadderTypes.Bool,
            (LadderTypes.Timer, "ET") => LadderTypes.Time,
            (LadderTypes.Counter, "Q") => LadderTypes.Bool,
            (LadderTypes.Counter, "CV") => LadderTypes.Int,
            _ => throw Outside(text),
        };
        var fits = use == OperandUse.Bool
            ? found == LadderTypes.Bool
            : found is LadderTypes.Int or LadderTypes.DInt or LadderTypes.Real or LadderTypes.Time;
        return fits ? (member == null ? variable.Name : variable.Name + "." + member) : throw Outside(text);
    }

    /// <summary>Checks the variable of a timer or counter instruction and returns its declared name.</summary>
    public string Instance(string name, string neutralType)
    {
        if (Open)
        {
            return IsName(name) ? name : throw Outside(name);
        }
        var variable = Find(name);
        return variable?.NeutralType == neutralType ? variable.Name : throw Outside(name);
    }

    /// <summary>
    /// An initial value of zero or false says nothing: it is what a variable without one starts
    /// with, and Studio 5000 writes it for every tag it exports (measured). It is left out, so
    /// that a block reads the same whether or not the platform spelled the default.
    /// </summary>
    public static bool IsDefault(JsonElement? initial) =>
        initial is not { } value
        || value.ValueKind == JsonValueKind.False
        || (value.ValueKind == JsonValueKind.Number && value.GetDouble() == 0);

    public static LadderNotConvertibleException Outside(string operand) => new(Messages.ReadOperandOutside(operand));

    private static List<T> Section<T>(List<T> inputs, List<T> outputs, List<T> statics, LadderSection section) =>
        section == LadderSection.Input ? inputs : section == LadderSection.Output ? outputs : statics;
}

/// <summary>What the readers of both platforms share.</summary>
public static class LadderReading
{
    /// <summary>Parallel branches nest at most this deep in the neutral Ladder.</summary>
    public const int MaxDepth = 2;

    public static ExportedNetwork Converted(int index, LadderNetwork network) =>
        new() { Index = index, Status = NetworkStatus.Converted, Network = network };

    public static ExportedNetwork Unsupported(int index, string reason, string source) =>
        new() { Index = index, Status = NetworkStatus.Unsupported, Reason = reason, Source = source };

    public static ExportedNetwork Empty(int index) => new() { Index = index, Status = NetworkStatus.Empty };

    /// <summary>
    /// Runs the conversion of one network: what does not fit comes back unsupported with the
    /// reason and the manufacturer's text, never as something similar.
    /// </summary>
    public static ExportedNetwork Convert(int index, string source, Func<LadderNetwork?> convert)
    {
        try
        {
            var network = convert();
            if (network == null)
            {
                return Empty(index);
            }
            if (Depth(network.Conditions) > MaxDepth)
            {
                throw new LadderNotConvertibleException(Messages.ReadTooDeep());
            }
            return Converted(index, network);
        }
        catch (LadderNotConvertibleException error)
        {
            return Unsupported(index, error.Message, source);
        }
    }

    public static int Depth(IEnumerable<LadderCondition> conditions)
    {
        var depth = 0;
        foreach (var condition in conditions)
        {
            if (condition.Instruction == LadderInstructions.Or)
            {
                var inner = (condition.Branches ?? new List<List<LadderCondition>>()).Select(Depth).DefaultIfEmpty(0).Max();
                depth = Math.Max(depth, 1 + inner);
            }
        }
        return depth;
    }

    /// <summary>
    /// Builds the whole block when the interface is neutral and every network with logic was
    /// converted; otherwise leaves it null. Empty networks are not part of the block.
    /// </summary>
    public static void Assemble(LadderReadResult result, ReadSymbols symbols)
    {
        result.Interface = symbols.Loose();
        var neutral = symbols.Neutral();
        result.NeutralInterface = neutral;
        var converted = result.Networks.Where(network => network.Status == NetworkStatus.Converted).ToList();
        if (neutral == null || converted.Count == 0 || !ReadSymbols.IsName(result.Name)
            || result.Networks.Any(network => network.Status == NetworkStatus.Unsupported))
        {
            return;
        }
        result.Block = new LadderBlock { Name = result.Name, Description = result.Description, Interface = neutral };
        result.Block.Networks.AddRange(converted.Select(network => network.Network!));
    }

    /// <summary>A JSON value for the initial value of a variable; null when the text is not one.</summary>
    public static JsonElement? Json(string text)
    {
        try
        {
            using var document = JsonDocument.Parse(text);
            return document.RootElement.Clone();
        }
        catch (JsonException)
        {
            return null;
        }
    }

    public static LadderNotConvertibleException Shape(string detail) => new(Messages.ReadShape(detail));

    public static LadderNotConvertibleException UnknownInstruction(string instruction) => new(Messages.ReadUnknownInstruction(instruction));
}
