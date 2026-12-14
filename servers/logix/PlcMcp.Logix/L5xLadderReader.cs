using System.Globalization;
using System.Text;
using System.Text.Json;
using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Ladder;

namespace PlcMcp.Logix;

/// <summary>
/// Reads the rungs of an Add-On Instruction or of a routine of an L5X export as neutral Ladder
/// networks. It is the inverse of <see cref="L5xLadderWriter"/> and a pure function over text.
///
/// The text of a rung is parsed, never compared: Studio 5000 gives it back with spaces inside the
/// branches (measured in TESIS-TASK-C2-FACTIBILIDAD). The correspondences are those of the writer:
/// <c>.DN</c> and <c>.ACC</c> are the Q, ET and CV members; the preset of a timer or counter is
/// the default value of its tag; the reset of a CTU and the load of a CTD are a second branch of
/// the rung; a contact followed by <c>ONS</c> is an edge. A rung that does not fit comes back
/// unsupported with its reason and its text; it is never approximated.
/// </summary>
public static class L5xLadderReader
{
    private static readonly string[] BuiltInParameters = ["EnableIn", "EnableOut"];

    private static readonly Dictionary<string, string> Bits = new(StringComparer.Ordinal)
    {
        ["OTE"] = LadderInstructions.Coil,
        ["OTL"] = LadderInstructions.Set,
        ["OTU"] = LadderInstructions.Reset,
    };

    /// <summary>One element of a rung: an instruction with its operands, or parallel branches.</summary>
    private sealed class Element
    {
        public string Mnemonic { get; init; } = "";

        public List<string> Arguments { get; init; } = [];

        public List<List<Element>>? Branches { get; init; }

        public bool IsBranch => Branches != null;
    }

    /// <summary>The reset of a count-up or the load of a count-down, found in an extra branch.</summary>
    private sealed record Extra(string Mnemonic, string Contact, bool Negated);

    public static LadderReadResult ReadAoi(XElement aoi)
    {
        var variables = new List<ReadVariable>();
        var presets = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
        foreach (var parameter in aoi.Elements("Parameters").Elements("Parameter"))
        {
            var name = Name(parameter);
            if (!BuiltInParameters.Contains(name, StringComparer.OrdinalIgnoreCase))
            {
                var section = (string?)parameter.Attribute("Usage") == "Output" ? LadderSection.Output : LadderSection.Input;
                // An InOut parameter is passed by reference: it has no equivalent in the neutral interface.
                var neutral = (string?)parameter.Attribute("Usage") == "InOut" ? null : NeutralType(parameter);
                variables.Add(new ReadVariable(section, name, Type(parameter), neutral, Initial(parameter, neutral)));
            }
        }
        foreach (var local in aoi.Elements("LocalTags").Elements("LocalTag"))
        {
            var neutral = NeutralType(local);
            variables.Add(new ReadVariable(LadderSection.Static, Name(local), Type(local), neutral, Initial(local, neutral)));
            if (Preset(local) is { } preset)
            {
                presets[Name(local)] = preset;
            }
        }
        var symbols = new ReadSymbols(variables);
        var result = new LadderReadResult { Name = Name(aoi), Description = (aoi.Element("Description")?.Value ?? "").Trim() };
        ReadContent(result, aoi.Elements("Routines").Elements("Routine").FirstOrDefault(), symbols, presets);
        LadderReading.Assemble(result, symbols);
        return result;
    }

    /// <summary>
    /// A routine of a program. Its operands are tags of the controller or of the program, which
    /// the reader does not know: plain names are accepted and no whole block is built.
    /// </summary>
    public static LadderReadResult ReadRoutine(XElement routine)
    {
        var result = new LadderReadResult { Name = Name(routine), Description = (routine.Element("Description")?.Value ?? "").Trim() };
        var symbols = new ReadSymbols(null);
        ReadContent(result, routine, symbols, new Dictionary<string, int>());
        LadderReading.Assemble(result, symbols);
        return result;
    }

    private static void ReadContent(LadderReadResult result, XElement? routine, ReadSymbols symbols, Dictionary<string, int> presets)
    {
        result.Language = (string?)routine?.Attribute("Type") ?? "";
        if (routine == null)
        {
            return;
        }
        if (result.Language != "RLL")
        {
            // ST comes line by line; any other content is returned as its XML.
            var lines = routine.Descendants("Line").Select(line => line.Value).ToList();
            var source = lines.Count > 0
                ? string.Join("\n", lines)
                : string.Concat(routine.Elements().Select(element => element.ToString()));
            result.Networks.Add(LadderReading.Unsupported(0, Messages.ReadNotLadder(result.Language), source));
            return;
        }
        var rungs = routine.Descendants("Rung").ToList();
        var texts = rungs.Select(rung => (rung.Element("Text")?.Value ?? "").Trim()).ToList();
        var countDowns = CountDowns(texts);
        for (var index = 0; index < rungs.Count; index++)
        {
            var title = (rungs[index].Element("Comment")?.Value ?? "").Trim();
            var number = int.TryParse((string?)rungs[index].Attribute("Number"), NumberStyles.None, CultureInfo.InvariantCulture, out var parsed) ? parsed : index;
            var text = texts[index];
            result.Networks.Add(LadderReading.Convert(number, text, () =>
            {
                var network = new Converter(symbols, presets, countDowns).Rung(Parse(text));
                if (network != null)
                {
                    network.Title = title;
                }
                return network;
            }));
        }
    }

    /// <summary>The counters used by a CTD: their output is written as a comparison of the count.</summary>
    private static HashSet<string> CountDowns(IEnumerable<string> texts)
    {
        var found = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var text in texts)
        {
            try
            {
                Collect(Parse(text), found);
            }
            catch (LadderNotConvertibleException)
            {
                // A rung that cannot be parsed is reported when it is converted.
            }
        }
        return found;
    }

    private static void Collect(List<Element> series, HashSet<string> found)
    {
        foreach (var element in series)
        {
            if (element.IsBranch)
            {
                element.Branches!.ForEach(branch => Collect(branch, found));
            }
            else if (element.Mnemonic == "CTD" && element.Arguments.Count > 0)
            {
                found.Add(element.Arguments[0]);
            }
        }
    }

    // ------------------------------------------------------------------ interface

    private static string Name(XElement element) => (string?)element.Attribute("Name") ?? "";

    private static string Type(XElement element) => (string?)element.Attribute("DataType") ?? "";

    private static string? NeutralType(XElement element)
    {
        // An array is outside the model whatever its element type.
        if (!string.IsNullOrEmpty((string?)element.Attribute("Dimensions")) && (string?)element.Attribute("Dimensions") != "0")
        {
            return null;
        }
        return Type(element) switch
        {
            "BOOL" => LadderTypes.Bool,
            "INT" => LadderTypes.Int,
            "DINT" => LadderTypes.DInt,
            "REAL" => LadderTypes.Real,
            "TIMER" => LadderTypes.Timer,
            "COUNTER" => LadderTypes.Counter,
            _ => null,
        };
    }

    private static XElement? Decorated(XElement element) =>
        element.Elements("DefaultData").FirstOrDefault(data => (string?)data.Attribute("Format") == "Decorated");

    private static JsonElement? Initial(XElement element, string? neutral)
    {
        var value = (string?)Decorated(element)?.Element("DataValue")?.Attribute("Value");
        if (value == null || neutral == null)
        {
            return null;
        }
        if (neutral == LadderTypes.Bool)
        {
            return LadderReading.Json(value == "1" ? "true" : "false");
        }
        return LadderReading.Json(value)
            ?? (double.TryParse(value, NumberStyles.Float, CultureInfo.InvariantCulture, out var number)
                ? LadderReading.Json(number.ToString("R", CultureInfo.InvariantCulture))
                : null);
    }

    private static int? Preset(XElement local)
    {
        var value = (string?)Decorated(local)?.Element("Structure")?.Elements("DataValueMember")
            .FirstOrDefault(member => Name(member) == "PRE")?.Attribute("Value");
        return int.TryParse(value, NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture, out var preset) ? preset : null;
    }

    // ------------------------------------------------------------------ parser

    /// <summary>Parses the text of a rung into its series of instructions and branches.</summary>
    private static List<Element> Parse(string text)
    {
        var trimmed = text.Trim();
        if (!trimmed.EndsWith(';'))
        {
            throw LadderReading.Shape("el escalón no termina en punto y coma");
        }
        var position = 0;
        var body = trimmed[..^1];
        var series = Series(body, ref position);
        if (position < body.Length)
        {
            throw LadderReading.Shape($"texto inesperado en la posición {position + 1} del escalón");
        }
        return series;
    }

    private static List<Element> Series(string text, ref int position)
    {
        var series = new List<Element>();
        while (true)
        {
            Skip(text, ref position);
            if (position >= text.Length || text[position] is ',' or ']')
            {
                return series;
            }
            if (text[position] == '[')
            {
                position++;
                var branches = new List<List<Element>>();
                while (true)
                {
                    branches.Add(Series(text, ref position));
                    Skip(text, ref position);
                    if (position >= text.Length)
                    {
                        throw LadderReading.Shape("una rama no se cierra");
                    }
                    if (text[position++] == ']')
                    {
                        break;
                    }
                }
                if (branches.Any(branch => branch.Count == 0))
                {
                    throw LadderReading.Shape("una rama vacía (un puente sin instrucciones)");
                }
                series.Add(new Element { Branches = branches });
                continue;
            }
            series.Add(Instruction(text, ref position));
        }
    }

    private static Element Instruction(string text, ref int position)
    {
        var start = position;
        while (position < text.Length && (char.IsLetterOrDigit(text[position]) || text[position] == '_'))
        {
            position++;
        }
        var mnemonic = text[start..position];
        Skip(text, ref position);
        if (mnemonic.Length == 0 || position >= text.Length || text[position] != '(')
        {
            throw LadderReading.Shape($"texto inesperado en la posición {start + 1} del escalón");
        }
        position++;
        var arguments = new List<string>();
        var argument = new StringBuilder();
        var depth = 0;
        for (; position < text.Length; position++)
        {
            var character = text[position];
            if (character == ')' && depth == 0)
            {
                position++;
                var last = argument.ToString().Trim();
                if (last.Length > 0 || arguments.Count > 0)
                {
                    arguments.Add(last);
                }
                // An operand never holds another instruction: that is an unbalanced parenthesis.
                if (arguments.Any(candidate => candidate.Contains('(') || candidate.Contains(' ')))
                {
                    break;
                }
                return new Element { Mnemonic = mnemonic, Arguments = arguments };
            }
            if (character == ',' && depth == 0)
            {
                arguments.Add(argument.ToString().Trim());
                argument.Clear();
                continue;
            }
            depth += character is '(' or '[' ? 1 : character is ')' or ']' ? -1 : 0;
            argument.Append(character);
        }
        throw LadderReading.Shape($"los paréntesis de {mnemonic} no cierran o encierran una expresión");
    }

    private static void Skip(string text, ref int position)
    {
        while (position < text.Length && char.IsWhiteSpace(text[position]))
        {
            position++;
        }
    }

    // ------------------------------------------------------------------ conversion

    private sealed class Converter(ReadSymbols symbols, Dictionary<string, int> presets, HashSet<string> countDowns)
    {
        private readonly Dictionary<string, Extra> _extras = new(StringComparer.OrdinalIgnoreCase);

        /// <summary>The neutral network of a parsed rung; null for a rung without logic.</summary>
        public LadderNetwork? Rung(List<Element> rung)
        {
            if (rung.Count == 0 || (rung.Count == 1 && rung[0] is { IsBranch: false, Mnemonic: "NOP" }))
            {
                return null;
            }
            var main = Main(rung);
            var (conditions, outputs) = Split(main);
            var network = new LadderNetwork { Conditions = Conditions(conditions) };
            network.Outputs.AddRange(outputs.Select(Output));
            if (_extras.Count > 0)
            {
                throw LadderReading.Shape($"una rama reinicia o carga {string.Join(", ", _extras.Keys)}, que no es un contador de este escalón");
            }
            return network;
        }

        /// <summary>
        /// Separates the extra branches of the counters: <c>[main ,XIC(r)RES(c) ]</c> for a
        /// count-up and <c>[main ,XIC(r)MOVE(preset,c.ACC) ]</c> for a count-down.
        /// </summary>
        private List<Element> Main(List<Element> rung)
        {
            if (rung.Count != 1 || !rung[0].IsBranch)
            {
                return rung;
            }
            var branches = rung[0].Branches!;
            var extras = new List<(string Instance, Extra Extra)>();
            foreach (var branch in branches.Skip(1))
            {
                if (branch.Count != 2 || branch[0].IsBranch || branch[1].IsBranch
                    || branch[0].Mnemonic is not ("XIC" or "XIO") || branch[0].Arguments.Count != 1)
                {
                    return rung;
                }
                var last = branch[1];
                var instance = last switch
                {
                    { Mnemonic: "RES", Arguments.Count: 1 } => last.Arguments[0],
                    { Mnemonic: "MOVE", Arguments.Count: 2 } when last.Arguments[1].EndsWith(".ACC", StringComparison.OrdinalIgnoreCase)
                        => last.Arguments[1][..^4],
                    _ => null,
                };
                if (instance == null)
                {
                    return rung;
                }
                extras.Add((instance, new Extra(last.Mnemonic, branch[0].Arguments[0], branch[0].Mnemonic == "XIO")));
            }
            foreach (var (instance, extra) in extras)
            {
                _extras[instance] = extra;
            }
            return branches[0];
        }

        /// <summary>The conditions of a series and the outputs that close it.</summary>
        private static (List<Element> Conditions, List<Element> Outputs) Split(List<Element> series)
        {
            var last = series[^1];
            List<Element> outputs;
            if (!last.IsBranch)
            {
                outputs = [last];
            }
            else if (last.Branches!.All(branch => branch.Count == 1 && !branch[0].IsBranch && IsOutput(branch[0].Mnemonic)))
            {
                outputs = last.Branches!.Select(branch => branch[0]).ToList();
            }
            else if (last.Branches!.Any(branch => branch.Any(HasOutput)))
            {
                throw LadderReading.Shape("una salida tiene condiciones propias dentro de una rama");
            }
            else
            {
                throw LadderReading.Shape("el escalón no termina en una salida");
            }
            var conditions = series.Take(series.Count - 1).ToList();
            if (conditions.Any(HasOutput))
            {
                throw LadderReading.Shape("hay una salida antes del final del escalón");
            }
            return (conditions, outputs);
        }

        private static bool IsOutput(string mnemonic) => !IsCondition(mnemonic);

        private static bool IsCondition(string mnemonic) =>
            mnemonic is "XIC" or "XIO" or "ONS" || LadderInstructions.IsCompare(mnemonic);

        private static bool HasOutput(Element element) =>
            element.IsBranch ? element.Branches!.Any(branch => branch.Any(HasOutput)) : IsOutput(element.Mnemonic);

        private List<LadderCondition> Conditions(List<Element> series)
        {
            var conditions = new List<LadderCondition>();
            for (var index = 0; index < series.Count; index++)
            {
                var element = series[index];
                if (element.IsBranch)
                {
                    conditions.Add(new LadderCondition
                    {
                        Instruction = LadderInstructions.Or,
                        Branches = element.Branches!.Select(Conditions).ToList(),
                    });
                    continue;
                }
                var arguments = element.Arguments;
                switch (element.Mnemonic)
                {
                    case "XIC" or "XIO" when arguments.Count == 1:
                        var negated = element.Mnemonic == "XIO";
                        if (index + 1 < series.Count && series[index + 1] is { IsBranch: false, Mnemonic: "ONS", Arguments.Count: 1 } shot)
                        {
                            conditions.Add(new LadderCondition
                            {
                                Instruction = negated ? LadderInstructions.FallingEdge : LadderInstructions.RisingEdge,
                                Operand = Operand(arguments[0], OperandUse.Bool),
                                Memory = Operand(shot.Arguments[0], OperandUse.Bool),
                            });
                            index++;
                            break;
                        }
                        conditions.Add(new LadderCondition
                        {
                            Instruction = negated ? LadderInstructions.NormallyClosed : LadderInstructions.NormallyOpen,
                            Operand = Operand(arguments[0], OperandUse.Bool),
                        });
                        break;
                    case "ONS":
                        throw LadderReading.Shape("un ONS sin el contacto que lo precede");
                    case var compare when LadderInstructions.IsCompare(compare) && arguments.Count == 2:
                        conditions.Add(Compare(compare, arguments[0], arguments[1]));
                        break;
                    default:
                        throw IsOutput(element.Mnemonic) && arguments.Count > 0 && Known(element.Mnemonic)
                            ? LadderReading.Shape("hay una salida antes del final del escalón")
                            : LadderReading.UnknownInstruction(element.Mnemonic);
                }
            }
            return conditions;
        }

        /// <summary>
        /// A comparison. The output of a count-down has no bit in Logix: the writer writes it as
        /// <c>LE(c.ACC,0)</c> (and negated as <c>GT(c.ACC,0)</c>), and it is read back as a contact.
        /// </summary>
        private LadderCondition Compare(string instruction, string left, string right)
        {
            if (right == "0" && instruction is LadderInstructions.Le or LadderInstructions.Gt
                && left.EndsWith(".ACC", StringComparison.OrdinalIgnoreCase) && countDowns.Contains(left[..^4]))
            {
                return new LadderCondition
                {
                    Instruction = instruction == LadderInstructions.Le ? LadderInstructions.NormallyOpen : LadderInstructions.NormallyClosed,
                    Operand = symbols.Operand(symbols.Instance(left[..^4], LadderTypes.Counter) + ".Q", OperandUse.Bool),
                };
            }
            return new LadderCondition
            {
                Instruction = instruction,
                Left = Operand(left, OperandUse.Numeric),
                Right = Operand(right, OperandUse.Numeric),
            };
        }

        private static bool Known(string mnemonic) =>
            Bits.ContainsKey(mnemonic) || mnemonic == "MOVE"
            || LadderInstructions.IsTimer(mnemonic) || LadderInstructions.IsCounter(mnemonic) || LadderInstructions.IsMath(mnemonic);

        private LadderOutput Output(Element element)
        {
            var mnemonic = element.Mnemonic;
            var arguments = element.Arguments;
            if (Bits.TryGetValue(mnemonic, out var bit) && arguments.Count == 1)
            {
                return new LadderOutput { Instruction = bit, Operand = Operand(arguments[0], OperandUse.Bool) };
            }
            if (LadderInstructions.IsTimer(mnemonic) && arguments.Count == 3)
            {
                var instance = symbols.Instance(Plain(arguments[0]), LadderTypes.Timer);
                return new LadderOutput { Instruction = mnemonic, Instance = instance, PresetMs = PresetOf(mnemonic, instance) };
            }
            if (LadderInstructions.IsCounter(mnemonic) && arguments.Count == 3)
            {
                var instance = symbols.Instance(Plain(arguments[0]), LadderTypes.Counter);
                var expected = mnemonic == LadderInstructions.Ctu ? "RES" : "MOVE";
                if (!_extras.TryGetValue(instance, out var extra) || extra.Mnemonic != expected || extra.Negated)
                {
                    throw LadderReading.Shape(mnemonic == LadderInstructions.Ctu
                        ? "la instrucción CTU no tiene en el mismo escalón la rama que reinicia el contador"
                        : "la instrucción CTD no tiene en el mismo escalón la rama que carga el contador");
                }
                _extras.Remove(instance);
                return new LadderOutput
                {
                    Instruction = mnemonic,
                    Instance = instance,
                    Preset = PresetOf(mnemonic, instance),
                    Reset = Operand(extra.Contact, OperandUse.Bool),
                };
            }
            if (LadderInstructions.IsMath(mnemonic) && arguments.Count == 3)
            {
                return new LadderOutput
                {
                    Instruction = mnemonic,
                    In1 = Operand(arguments[0], OperandUse.Numeric),
                    In2 = Operand(arguments[1], OperandUse.Numeric),
                    Out = Variable(arguments[2]),
                };
            }
            if (mnemonic == "MOVE" && arguments.Count == 2)
            {
                return new LadderOutput { Instruction = LadderInstructions.Move, In = Operand(arguments[0], OperandUse.Numeric), Out = Variable(arguments[1]) };
            }
            throw IsCondition(mnemonic)
                ? LadderReading.Shape("el escalón no termina en una salida")
                : LadderReading.UnknownInstruction(mnemonic);
        }

        /// <summary>The preset lives in the tag, not in the rung: without the tag it is unknown.</summary>
        private int PresetOf(string mnemonic, string instance) =>
            presets.TryGetValue(instance, out var preset)
                ? preset
                : throw LadderReading.Shape($"el preajuste de {mnemonic} está en el tag {instance}, que el lector no tiene");

        /// <summary>The destination of a calculation: a numeric variable, never a literal.</summary>
        private string Variable(string text) =>
            ReadSymbols.IsLiteral(text) ? throw ReadSymbols.Outside(text) : Operand(text, OperandUse.Numeric);

        private static string Plain(string text) => text.Contains('.') || text.Contains('[') ? throw ReadSymbols.Outside(text) : text;

        /// <summary>An operand of Logix in the neutral form: DN is Q, ACC is ET or CV.</summary>
        private string Operand(string text, OperandUse use)
        {
            if (ReadSymbols.IsLiteral(text))
            {
                return symbols.Operand(text, use);
            }
            var dot = text.IndexOf('.');
            if (dot < 0 || text.Contains('['))
            {
                return text.Contains('[') ? throw ReadSymbols.Outside(text) : symbols.Operand(text, use);
            }
            var name = text[..dot];
            var member = text[(dot + 1)..].ToUpperInvariant();
            var type = symbols.Find(name)?.NeutralType;
            var neutral = (type, member) switch
            {
                (LadderTypes.Timer, "DN") => "Q",
                (LadderTypes.Timer, "ACC") => "ET",
                // The Q of a count-down is not its DN bit (see Compare).
                (LadderTypes.Counter, "DN") when !countDowns.Contains(name) => "Q",
                (LadderTypes.Counter, "ACC") => "CV",
                _ => throw ReadSymbols.Outside(text),
            };
            return symbols.Operand(name + "." + neutral, use);
        }
    }
}
