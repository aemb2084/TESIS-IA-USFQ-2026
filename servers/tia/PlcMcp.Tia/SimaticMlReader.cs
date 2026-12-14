using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text;
using System.Text.Json;
using System.Text.RegularExpressions;
using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Ladder;

namespace PlcMcp.Tia
{
    /// <summary>
    /// Reads the networks of a block exported as SimaticML (TIA Portal V20) as neutral Ladder
    /// networks. It is the inverse of <see cref="SimaticMlWriter"/> and a pure function over XML.
    ///
    /// A Ladder network of TIA Portal is a graph of parts and wires; the neutral model is a
    /// series/parallel tree. The graph is followed by the identifiers of its wires, never by
    /// their order: the editor writes them in another order than the writer (measured in
    /// TESIS-TASK-C2-FACTIBILIDAD). Each output is walked back to the power rail; parallel
    /// branches are the inputs of an <c>O</c> part and what they share is the series before it.
    /// A network that is not such a tree, or uses anything outside the model, comes back
    /// unsupported with its reason and its XML; it is never approximated.
    /// </summary>
    public static class SimaticMlReader
    {
        private const string FlgNetName = "FlgNet";

        private static readonly Regex TimePart = new Regex(@"(\d+)(MS|D|H|M|S)", RegexOptions.CultureInvariant);

        private static readonly Dictionary<string, string> Compares = new Dictionary<string, string>(StringComparer.Ordinal)
        {
            ["Eq"] = LadderInstructions.Eq,
            ["Ne"] = LadderInstructions.Ne,
            ["Gt"] = LadderInstructions.Gt,
            ["Ge"] = LadderInstructions.Ge,
            ["Lt"] = LadderInstructions.Lt,
            ["Le"] = LadderInstructions.Le,
        };

        private static readonly Dictionary<string, string> Coils = new Dictionary<string, string>(StringComparer.Ordinal)
        {
            ["Coil"] = LadderInstructions.Coil,
            ["SCoil"] = LadderInstructions.Set,
            ["RCoil"] = LadderInstructions.Reset,
        };

        private static readonly Dictionary<string, string> Maths = new Dictionary<string, string>(StringComparer.Ordinal)
        {
            ["Add"] = LadderInstructions.Add,
            ["Sub"] = LadderInstructions.Sub,
            ["Mul"] = LadderInstructions.Mul,
            ["Div"] = LadderInstructions.Div,
        };

        // The pins that give power or a value; every other pin of a part takes one.
        private static readonly HashSet<string> OutputPins = new HashSet<string>(StringComparer.Ordinal)
        {
            "out", "out1", "eno", "ENO", "Q", "ET", "CV", "QU", "QD",
        };

        public static LadderReadResult Read(XDocument document)
        {
            var block = document.Root?.Elements().FirstOrDefault(element => element.Name.LocalName.StartsWith("SW.Blocks.", StringComparison.Ordinal))
                ?? throw new FormatException("The document has no block.");
            var attributes = block.Element("AttributeList");
            var result = new LadderReadResult
            {
                Name = attributes?.Element("Name")?.Value ?? "",
                Language = attributes?.Element("ProgrammingLanguage")?.Value ?? "",
                Description = Text(block.Element("ObjectList"), "Comment"),
            };
            // An OB works on global tags, which the reader does not know.
            var symbols = new ReadSymbols(block.Name.LocalName == "SW.Blocks.OB" ? null : Variables(block));
            var number = 0;
            foreach (var unit in block.Element("ObjectList")?.Elements("SW.Blocks.CompileUnit") ?? Enumerable.Empty<XElement>())
            {
                number++;
                var unitAttributes = unit.Element("AttributeList");
                var language = unitAttributes?.Element("ProgrammingLanguage")?.Value ?? "";
                var source = unitAttributes?.Element("NetworkSource")?.Elements().FirstOrDefault();
                var title = Text(unit.Element("ObjectList"), "Title");
                if (source == null)
                {
                    result.Networks.Add(LadderReading.Empty(number));
                }
                else if (language != "LAD" || source.Name.LocalName != FlgNetName)
                {
                    result.Networks.Add(LadderReading.Unsupported(number, Messages.ReadNotLadder(language), SourceText(source)));
                }
                else
                {
                    result.Networks.Add(LadderReading.Convert(number, source.ToString(), () =>
                    {
                        var network = new Graph(source, symbols).Network();
                        if (network != null)
                        {
                            network.Title = title;
                        }
                        return network;
                    }));
                }
            }
            LadderReading.Assemble(result, symbols);
            // The interface of an OB is returned as the platform gives it, although its networks
            // are not checked against it.
            result.Interface ??= SimaticMlInterface.Read(document);
            return result;
        }

        // ------------------------------------------------------------------ interface and texts

        private static List<ReadVariable> Variables(XElement block)
        {
            var variables = new List<ReadVariable>();
            foreach (var section in block.Descendants().Where(element => element.Name.LocalName == "Section"))
            {
                if (section.Parent?.Parent?.Name.LocalName != "Interface")
                {
                    continue;
                }
                var name = (string?)section.Attribute("Name");
                LadderSection? target = name == "Input" ? LadderSection.Input
                    : name == "Output" || name == "Return" ? LadderSection.Output
                    : name == "Static" ? LadderSection.Static
                    : (LadderSection?)null;
                foreach (var member in section.Elements().Where(element => element.Name.LocalName == "Member"))
                {
                    var type = (string?)member.Attribute("Datatype") ?? "";
                    // InOut, Temp and Constant have no place in the neutral interface: a block that
                    // declares one keeps its networks but is not rebuilt as a whole block.
                    var neutral = target == null || name == "Return" ? null : NeutralType(type);
                    var start = member.Elements().FirstOrDefault(element => element.Name.LocalName == "StartValue")?.Value;
                    variables.Add(new ReadVariable(target ?? LadderSection.Static, (string?)member.Attribute("Name") ?? "", type, neutral, Initial(neutral, start)));
                }
            }
            return variables;
        }

        private static string? NeutralType(string type)
        {
            switch (type)
            {
                case "Bool":
                    return LadderTypes.Bool;
                case "Int":
                    return LadderTypes.Int;
                case "DInt":
                    return LadderTypes.DInt;
                case "Real":
                    return LadderTypes.Real;
                case "Time":
                    return LadderTypes.Time;
                case "TON_TIME":
                case "TOF_TIME":
                    return LadderTypes.Timer;
                case "CTU_INT":
                case "CTD_INT":
                    return LadderTypes.Counter;
                default:
                    return null;
            }
        }

        private static JsonElement? Initial(string? neutral, string? start)
        {
            if (neutral == null || string.IsNullOrWhiteSpace(start))
            {
                return null;
            }
            var text = start!.Trim();
            if (neutral == LadderTypes.Bool)
            {
                return LadderReading.Json(text.ToLowerInvariant());
            }
            if (neutral == LadderTypes.Time)
            {
                return Milliseconds(text) is int milliseconds ? LadderReading.Json(milliseconds.ToString(CultureInfo.InvariantCulture)) : null;
            }
            return LadderReading.Json(text);
        }

        /// <summary>The first text of a multilingual text of an object list (Title, Comment).</summary>
        private static string Text(XElement? objects, string composition) =>
            objects?.Elements("MultilingualText")
                .Where(text => (string?)text.Attribute("CompositionName") == composition)
                .Descendants("Text").Select(text => text.Value.Trim()).FirstOrDefault(text => text.Length > 0) ?? "";

        /// <summary>
        /// A time literal of TIA Portal (<c>T#5S</c>, <c>T#1M30S</c>, <c>T#2S_500MS</c>) in
        /// milliseconds; null when it is not one.
        /// </summary>
        public static int? Milliseconds(string literal)
        {
            var text = literal.Trim().ToUpperInvariant().Replace("_", "");
            var prefix = text.StartsWith("TIME#", StringComparison.Ordinal) ? 5 : text.StartsWith("T#", StringComparison.Ordinal) ? 2 : -1;
            if (prefix < 0)
            {
                return null;
            }
            var body = text.Substring(prefix);
            long total = 0;
            var consumed = 0;
            foreach (Match part in TimePart.Matches(body))
            {
                if (part.Index != consumed)
                {
                    return null;
                }
                consumed += part.Length;
                var value = long.Parse(part.Groups[1].Value, CultureInfo.InvariantCulture);
                switch (part.Groups[2].Value)
                {
                    case "D":
                        total += value * 86400000;
                        break;
                    case "H":
                        total += value * 3600000;
                        break;
                    case "M":
                        total += value * 60000;
                        break;
                    case "S":
                        total += value * 1000;
                        break;
                    default:
                        total += value;
                        break;
                }
            }
            return consumed == body.Length && consumed > 0 && total <= int.MaxValue ? (int)total : (int?)null;
        }

        /// <summary>
        /// The text of a network that is not Ladder. Structured text is exported as tokens
        /// (measured): the text is rebuilt from them; anything else is returned as its XML.
        /// </summary>
        private static string SourceText(XElement source)
        {
            if (source.Name.LocalName != "StructuredText")
            {
                return source.ToString();
            }
            var text = new StringBuilder();
            Tokens(source, text);
            return text.ToString().Trim('\n');
        }

        private static void Tokens(XElement parent, StringBuilder text)
        {
            foreach (var element in parent.Elements())
            {
                switch (element.Name.LocalName)
                {
                    case "Token":
                        text.Append((string?)element.Attribute("Text"));
                        break;
                    case "Blank":
                        text.Append(' ', Count(element));
                        break;
                    case "NewLine":
                        text.Append('\n', Count(element));
                        break;
                    case "Access":
                        var scope = (string?)element.Attribute("Scope");
                        if (element.Elements().Any(child => child.Name.LocalName == "Symbol"))
                        {
                            var components = element.Descendants().Where(child => child.Name.LocalName == "Component").Select(child => (string?)child.Attribute("Name"));
                            text.Append(scope == "LocalVariable" ? "#" + string.Join(".", components) : string.Join(".", components.Select(name => "\"" + name + "\"")));
                        }
                        else if (element.Descendants().FirstOrDefault(child => child.Name.LocalName == "ConstantValue") is XElement constant)
                        {
                            text.Append(constant.Value);
                        }
                        else
                        {
                            Tokens(element, text);
                        }
                        break;
                    case "Instruction":
                        text.Append((string?)element.Attribute("Name"));
                        Tokens(element, text);
                        break;
                    case "LineComment":
                    case "Comment":
                        text.Append("//").Append(string.Concat(element.Descendants().Where(child => child.Name.LocalName == "Text").Select(child => child.Value)));
                        break;
                    default:
                        Tokens(element, text);
                        break;
                }
            }
        }

        private static int Count(XElement element) =>
            int.TryParse((string?)element.Attribute("Num"), NumberStyles.None, CultureInfo.InvariantCulture, out var count) ? count : 1;

        // ------------------------------------------------------------------ the graph of one network

        /// <summary>Where a pin takes its power or its value from.</summary>
        private sealed class Source
        {
            public bool Rail { get; set; }

            public string? Part { get; set; }

            public string? Pin { get; set; }

            public string? Access { get; set; }
        }

        /// <summary>One condition of the tree with the part it came from.</summary>
        private sealed class Node
        {
            public Node(string part, LadderCondition condition, IEnumerable<string>? parts = null)
            {
                Part = part;
                Condition = condition;
                Parts = (parts ?? new[] { part }).ToList();
            }

            /// <summary>Every part inside this node: itself, or those of the branches of a union.</summary>
            public List<string> Parts { get; }

            public string Part { get; }

            public LadderCondition Condition { get; }
        }

        private sealed class Graph
        {
            private readonly XNamespace _ns;
            private readonly ReadSymbols _symbols;
            private readonly Dictionary<string, XElement> _parts = new Dictionary<string, XElement>(StringComparer.Ordinal);
            private readonly Dictionary<string, XElement> _accesses = new Dictionary<string, XElement>(StringComparer.Ordinal);
            private readonly Dictionary<string, Source> _inputs = new Dictionary<string, Source>(StringComparer.Ordinal);
            private readonly Dictionary<string, string> _stores = new Dictionary<string, string>(StringComparer.Ordinal);
            private readonly List<XElement> _order = new List<XElement>();
            private readonly HashSet<string> _used = new HashSet<string>(StringComparer.Ordinal);

            public Graph(XElement flgNet, ReadSymbols symbols)
            {
                _ns = flgNet.Name.Namespace;
                _symbols = symbols;
                foreach (var element in flgNet.Element(_ns + "Parts")?.Elements() ?? Enumerable.Empty<XElement>())
                {
                    var uid = (string?)element.Attribute("UId") ?? "";
                    if (element.Name.LocalName == "Access")
                    {
                        _accesses[uid] = element;
                    }
                    else if (element.Name.LocalName == "Part")
                    {
                        _parts[uid] = element;
                        _order.Add(element);
                    }
                    else if (element.Name.LocalName == "Call")
                    {
                        var info = element.Element(_ns + "CallInfo");
                        throw LadderReading.Shape($"llama al bloque {(string?)info?.Attribute("Name")} ({(string?)info?.Attribute("BlockType")}), y una llamada no es una instrucción del modelo");
                    }
                    else
                    {
                        throw LadderReading.UnknownInstruction(element.Name.LocalName);
                    }
                }
                foreach (var wire in flgNet.Element(_ns + "Wires")?.Elements(_ns + "Wire") ?? Enumerable.Empty<XElement>())
                {
                    Wire(wire);
                }
            }

            /// <summary>The neutral network; null when the network has no parts.</summary>
            public LadderNetwork? Network()
            {
                if (_order.Count == 0)
                {
                    return null;
                }
                foreach (var part in _order)
                {
                    var name = PartName(part);
                    if (!IsCondition(name) && !IsOutput(name))
                    {
                        throw LadderReading.UnknownInstruction(name);
                    }
                }
                var outputs = _order.Where(part => IsOutput(PartName(part))).ToList();
                if (outputs.Count == 0)
                {
                    throw LadderReading.Shape("no termina en una salida");
                }
                var network = new LadderNetwork();
                List<Node>? shared = null;
                foreach (var output in outputs)
                {
                    var series = Power(Uid(output), PowerPin(PartName(output)));
                    if (shared != null && !shared.Select(node => node.Part).SequenceEqual(series.Select(node => node.Part)))
                    {
                        throw LadderReading.Shape("las salidas no comparten las mismas condiciones (una salida tiene condiciones propias)");
                    }
                    shared ??= series;
                    network.Outputs.Add(Output(output));
                }
                network.Conditions = shared!.Select(node => node.Condition).ToList();
                var conditionParts = _order.Where(part => IsCondition(PartName(part))).Select(Uid).ToList();
                if (conditionParts.Any(uid => !_used.Contains(uid)))
                {
                    throw LadderReading.Shape("tiene condiciones que no llegan a ninguna salida");
                }
                return network;
            }

            private void Wire(XElement wire)
            {
                Source? source = null;
                var destinations = new List<XElement>();
                var idents = new List<string>();
                foreach (var end in wire.Elements())
                {
                    switch (end.Name.LocalName)
                    {
                        case "Powerrail":
                            source = Only(source, new Source { Rail = true });
                            break;
                        case "NameCon" when OutputPins.Contains((string?)end.Attribute("Name") ?? ""):
                            source = Only(source, new Source { Part = (string?)end.Attribute("UId"), Pin = (string?)end.Attribute("Name") });
                            break;
                        case "NameCon":
                            destinations.Add(end);
                            break;
                        case "IdentCon":
                            idents.Add((string?)end.Attribute("UId") ?? "");
                            break;
                        case "OpenCon":
                            break;
                        default:
                            throw LadderReading.Shape($"tiene una conexión {end.Name.LocalName} que el lector no conoce");
                    }
                }
                if (source == null)
                {
                    // A value: one access feeds the input pins.
                    if (idents.Count != 1)
                    {
                        throw LadderReading.Shape("tiene un cable sin origen");
                    }
                    source = new Source { Access = idents[0] };
                }
                else if (idents.Count > 0)
                {
                    // The output pin of a box writes a variable.
                    if (source.Rail || idents.Count != 1)
                    {
                        throw LadderReading.Shape("tiene un cable que une la barra con un operando");
                    }
                    _stores[source.Part + "." + source.Pin] = idents[0];
                }
                foreach (var destination in destinations)
                {
                    _inputs[(string?)destination.Attribute("UId") + "." + (string?)destination.Attribute("Name")] = source;
                }
            }

            private static Source Only(Source? existing, Source found) =>
                existing == null ? found : throw LadderReading.Shape("tiene un cable con dos orígenes");

            private static string Uid(XElement element) => (string?)element.Attribute("UId") ?? "";

            private static string PartName(XElement part) => (string?)part.Attribute("Name") ?? "";

            private static bool IsCondition(string name) =>
                name == "Contact" || name == "PContact" || name == "NContact" || name == "O" || Compares.ContainsKey(name);

            private static bool IsOutput(string name) =>
                Coils.ContainsKey(name) || Maths.ContainsKey(name) || name == "Move" || name == "TON" || name == "TOF" || name == "CTU" || name == "CTD";

            private static string PowerPin(string name) =>
                Coils.ContainsKey(name) ? "in" : name == "TON" || name == "TOF" ? "IN" : name == "CTU" ? "CU" : name == "CTD" ? "CD" : "en";

            private IEnumerable<string> Components(XElement owner) =>
                owner.Descendants(_ns + "Component").Select(component => (string?)component.Attribute("Name") ?? "");

            /// <summary>The series of conditions between the power rail and an input pin.</summary>
            private List<Node> Power(string part, string pin)
            {
                if (!_inputs.TryGetValue(part + "." + pin, out var source))
                {
                    throw LadderReading.Shape($"el pin {pin} de {PartName(_parts[part])} no está conectado");
                }
                if (source.Rail)
                {
                    return new List<Node>();
                }
                if (source.Part == null || !_parts.TryGetValue(source.Part, out var from))
                {
                    throw LadderReading.Shape($"el pin {pin} de {PartName(_parts[part])} recibe un valor y no la corriente");
                }
                var name = PartName(from);
                if (!IsCondition(name))
                {
                    throw LadderReading.Shape($"una salida está encadenada tras {name} (pin {source.Pin})");
                }
                var uid = source.Part;
                if (!_used.Add(uid) && name != "O")
                {
                    // The same contact reached twice: two outputs after it is fine, anything else is not a tree.
                    return Cached(uid);
                }
                List<Node> series;
                if (name == "O")
                {
                    series = Parallel(from);
                }
                else
                {
                    series = Power(uid, name == "Contact" ? "in" : "pre");
                    series.Add(new Node(uid, Condition(from, name)));
                }
                _cache[uid] = series;
                return new List<Node>(series);
            }

            private readonly Dictionary<string, List<Node>> _cache = new Dictionary<string, List<Node>>(StringComparer.Ordinal);

            private List<Node> Cached(string uid) =>
                _cache.TryGetValue(uid, out var series)
                    ? new List<Node>(series)
                    : throw LadderReading.Shape("los cables forman un ciclo");

            /// <summary>
            /// An <c>O</c> part: its inputs are the parallel branches. What every branch starts
            /// with is the series before the branching, and the rest of each is the branch.
            /// </summary>
            private List<Node> Parallel(XElement part)
            {
                var uid = Uid(part);
                var cardinality = part.Elements(_ns + "TemplateValue").Where(value => (string?)value.Attribute("Name") == "Card").Select(value => value.Value).FirstOrDefault();
                if (!int.TryParse(cardinality, NumberStyles.None, CultureInfo.InvariantCulture, out var count) || count < 2)
                {
                    throw LadderReading.Shape("una unión en paralelo sin número de ramas");
                }
                var branches = Enumerable.Range(1, count).Select(index => Power(uid, "in" + index.ToString(CultureInfo.InvariantCulture))).ToList();
                var shared = 0;
                while (branches.All(branch => branch.Count > shared && branch[shared].Part == branches[0][shared].Part))
                {
                    shared++;
                }
                var own = Factor(branches.Select(branch => branch.Skip(shared).ToList()).ToList(), uid);
                // A part in two branches means the graph is not a series/parallel tree.
                if (own.SelectMany(branch => branch.SelectMany(node => node.Parts)).GroupBy(id => id).Any(group => group.Count() > 1))
                {
                    throw LadderReading.Shape("los cables no forman ramas en serie y en paralelo");
                }
                var series = branches[0].Take(shared).ToList();
                series.Add(Union(uid, own));
                return series;
            }

            /// <summary>
            /// TIA Portal exports nested branches as one union whose inputs repeat the contacts
            /// they share (measured): <c>a·b + a·c + d</c> for <c>a·(b + c) + d</c>. Branches that
            /// start with the same part are put back together under that part; it is the same
            /// logic. Branches that share a part anywhere else are not a tree and are rejected
            /// by the caller.
            /// </summary>
            private static List<List<Node>> Factor(List<List<Node>> branches, string union)
            {
                if (branches.Any(branch => branch.Count == 0))
                {
                    throw LadderReading.Shape("una rama vacía (un puente sin instrucciones)");
                }
                var result = new List<List<Node>>();
                foreach (var group in branches.GroupBy(branch => branch[0].Part))
                {
                    var members = group.ToList();
                    if (members.Count == 1)
                    {
                        result.Add(members[0]);
                        continue;
                    }
                    var shared = 0;
                    while (members.All(branch => branch.Count > shared && branch[shared].Part == members[0][shared].Part))
                    {
                        shared++;
                    }
                    var nested = union + "/" + group.Key;
                    var series = members[0].Take(shared).ToList();
                    series.Add(Union(nested, Factor(members.Select(branch => branch.Skip(shared).ToList()).ToList(), nested)));
                    result.Add(series);
                }
                return result;
            }

            private static Node Union(string uid, List<List<Node>> branches) =>
                new Node(
                    uid,
                    new LadderCondition
                    {
                        Instruction = LadderInstructions.Or,
                        Branches = branches.Select(branch => branch.Select(node => node.Condition).ToList()).ToList(),
                    },
                    branches.SelectMany(branch => branch.SelectMany(node => node.Parts)));

            private LadderCondition Condition(XElement part, string name)
            {
                var uid = Uid(part);
                if (name == "Contact")
                {
                    if (part.Elements(_ns + "Negated").Any(negated => (string?)negated.Attribute("Name") != "operand"))
                    {
                        throw LadderReading.Shape("un contacto con un pin negado que no es su operando");
                    }
                    return new LadderCondition
                    {
                        Instruction = part.Elements(_ns + "Negated").Any() ? LadderInstructions.NormallyClosed : LadderInstructions.NormallyOpen,
                        Operand = Value(uid, "operand", OperandUse.Bool),
                    };
                }
                NoNegation(part);
                if (name == "PContact" || name == "NContact")
                {
                    return new LadderCondition
                    {
                        Instruction = name == "PContact" ? LadderInstructions.RisingEdge : LadderInstructions.FallingEdge,
                        Operand = Value(uid, "operand", OperandUse.Bool),
                        Memory = Value(uid, "bit", OperandUse.Bool),
                    };
                }
                return new LadderCondition
                {
                    Instruction = Compares[name],
                    Left = Value(uid, "in1", OperandUse.Numeric),
                    Right = Value(uid, "in2", OperandUse.Numeric),
                };
            }

            private void NoNegation(XElement part)
            {
                if (part.Elements(_ns + "Negated").Any())
                {
                    throw LadderReading.Shape($"{PartName(part)} tiene un pin negado");
                }
            }

            private LadderOutput Output(XElement part)
            {
                var uid = Uid(part);
                var name = PartName(part);
                NoNegation(part);
                if (Coils.TryGetValue(name, out var coil))
                {
                    return new LadderOutput { Instruction = coil, Operand = Value(uid, "operand", OperandUse.Bool) };
                }
                if (name == "TON" || name == "TOF")
                {
                    NoChain(uid, name, "Q", "ET");
                    return new LadderOutput
                    {
                        Instruction = name,
                        Instance = Instance(part, LadderTypes.Timer),
                        PresetMs = Constant(uid, "PT", name, time: true),
                    };
                }
                if (name == "CTU" || name == "CTD")
                {
                    NoChain(uid, name, "Q", "CV", "QU", "QD");
                    var up = name == "CTU";
                    if (!_inputs.ContainsKey(uid + "." + (up ? "R" : "LD")))
                    {
                        throw LadderReading.Shape($"la instrucción {name} no tiene conectado su pin de {(up ? "reinicio (R)" : "carga (LD)")}");
                    }
                    return new LadderOutput
                    {
                        Instruction = name,
                        Instance = Instance(part, LadderTypes.Counter),
                        Preset = Constant(uid, "PV", name, time: false),
                        Reset = Value(uid, up ? "R" : "LD", OperandUse.Bool),
                    };
                }
                if (Maths.TryGetValue(name, out var math))
                {
                    NoChain(uid, name, "eno", "ENO");
                    return new LadderOutput
                    {
                        Instruction = math,
                        In1 = Value(uid, "in1", OperandUse.Numeric),
                        In2 = Value(uid, "in2", OperandUse.Numeric),
                        Out = Stored(uid, "out", name),
                    };
                }
                NoChain(uid, name, "eno", "ENO");
                return new LadderOutput { Instruction = LadderInstructions.Move, In = Value(uid, "in", OperandUse.Numeric), Out = Stored(uid, "out1", name) };
            }

            /// <summary>Nothing may take its power from the outputs of a box.</summary>
            private void NoChain(string uid, string name, params string[] pins)
            {
                foreach (var pin in pins)
                {
                    if (_inputs.Values.Any(source => source.Part == uid && source.Pin == pin))
                    {
                        throw LadderReading.Shape($"una salida está encadenada tras {name} (pin {pin})");
                    }
                }
            }

            private string Instance(XElement part, string type)
            {
                var instance = part.Element(_ns + "Instance") ?? throw LadderReading.Shape($"{PartName(part)} no tiene instancia");
                var components = Components(instance).ToList();
                var scope = (string?)instance.Attribute("Scope");
                var name = string.Join(".", components);
                if (components.Count != 1 || (!_symbols.Open && scope != "LocalVariable"))
                {
                    throw ReadSymbols.Outside(name);
                }
                return _symbols.Instance(name, type);
            }

            /// <summary>The operand wired to an input pin, in the neutral form.</summary>
            private string Value(string part, string pin, OperandUse use)
            {
                if (!_inputs.TryGetValue(part + "." + pin, out var source))
                {
                    throw LadderReading.Shape($"el pin {pin} de {PartName(_parts[part])} no está conectado");
                }
                if (source.Access == null || !_accesses.TryGetValue(source.Access, out var access))
                {
                    throw LadderReading.Shape($"el pin {pin} de {PartName(_parts[part])} recibe la salida de otra instrucción y no un operando");
                }
                return Operand(access, use);
            }

            private string Stored(string part, string pin, string name)
            {
                if (!_stores.TryGetValue(part + "." + pin, out var uid) || !_accesses.TryGetValue(uid, out var access))
                {
                    throw LadderReading.Shape($"la salida {pin} de {name} no escribe una variable");
                }
                var operand = Operand(access, OperandUse.Numeric);
                return ReadSymbols.IsLiteral(operand) ? throw ReadSymbols.Outside(operand) : operand;
            }

            private int Constant(string part, string pin, string name, bool time)
            {
                if (_inputs.TryGetValue(part + "." + pin, out var source) && source.Access != null
                    && _accesses.TryGetValue(source.Access, out var access)
                    && access.Descendants(_ns + "ConstantValue").FirstOrDefault() is XElement constant)
                {
                    var value = time
                        ? Milliseconds(constant.Value)
                        : int.TryParse(constant.Value, NumberStyles.AllowLeadingSign, CultureInfo.InvariantCulture, out var number) ? number : (int?)null;
                    if (value != null)
                    {
                        return value.Value;
                    }
                }
                throw LadderReading.Shape($"el preajuste de {name} (pin {pin}) no es una constante");
            }

            private string Operand(XElement access, OperandUse use)
            {
                var scope = (string?)access.Attribute("Scope");
                if (access.Descendants(_ns + "ConstantValue").FirstOrDefault() is XElement constant)
                {
                    var literal = constant.Value.Trim();
                    var milliseconds = Milliseconds(literal);
                    return _symbols.Operand(milliseconds?.ToString(CultureInfo.InvariantCulture) ?? literal, use);
                }
                var components = Components(access).ToList();
                var text = string.Join(".", components);
                // An index, a slice or an absolute address is not a plain variable.
                if (components.Count == 0 || components.Count > 2 || access.Descendants(_ns + "Component").Any(component => component.HasElements)
                    || (!_symbols.Open && scope != "LocalVariable"))
                {
                    throw ReadSymbols.Outside(text.Length == 0 ? scope ?? "" : text);
                }
                if (components.Count == 1)
                {
                    return _symbols.Operand(text, use);
                }
                // A member of a timer or counter. Measured: the output of an IEC counter is QU or QD.
                var type = _symbols.Find(components[0])?.NeutralType;
                var member = components[1];
                string? neutral = null;
                if (type == LadderTypes.Timer && (member == "Q" || member == "ET"))
                {
                    neutral = member;
                }
                else if (type == LadderTypes.Counter)
                {
                    // The declared type says which counter it is, whatever network uses it.
                    var down = _symbols.Find(components[0])?.PlatformType == "CTD_INT";
                    neutral = member == "CV" ? "CV" : (member == "QD" && down) || (member == "QU" && !down) ? "Q" : null;
                }
                return neutral == null ? throw ReadSymbols.Outside(text) : _symbols.Operand(components[0] + "." + neutral, use);
            }
        }
    }
}
