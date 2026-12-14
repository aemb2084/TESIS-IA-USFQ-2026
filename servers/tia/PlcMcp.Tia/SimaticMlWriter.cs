using System;
using System.Collections.Generic;
using System.Globalization;
using System.Linq;
using System.Text.Json;
using System.Xml.Linq;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Ladder;

namespace PlcMcp.Tia
{
    /// <summary>
    /// Writes a neutral Ladder block as a function block in SimaticML (TIA Portal V20), ready for
    /// <c>Blocks.Import</c>. The language model never writes SimaticML: this is the deterministic
    /// translation (same block, same bytes).
    ///
    /// A Ladder network of TIA Portal is a graph of parts and wires. The neutral model is a
    /// series/parallel tree, so the graph is built by walking it: every condition takes the
    /// power of what precedes it and gives its own output; parallel branches start from the same
    /// source and are closed by an <c>O</c> part. The shapes of the parts were measured in
    /// TESIS-TASK-C5-FACTIBILIDAD and with the platform tests of TESIS-TASK-C5-TRADUCTORES.
    /// </summary>
    public sealed class SimaticMlWriter : ILadderWriter
    {
        private const string Platform = Platforms.Tia;
        private const string Culture = "en-US";
        private const int FirstUId = 21;

        private static readonly XNamespace Itf = "http://www.siemens.com/automation/Openness/SW/Interface/v5";
        private static readonly XNamespace Flg = "http://www.siemens.com/automation/Openness/SW/NetworkSource/FlgNet/v5";

        public LadderWriteResult Write(LadderBlock block) =>
            LadderWriting.Run(Platform, block, () => Document(block));

        private static string Document(LadderBlock block)
        {
            var symbols = new LadderSymbols(block);
            var ids = 0;
            string NextId() => (ids++).ToString("X", CultureInfo.InvariantCulture);

            var blockId = NextId();
            var objects = new XElement("ObjectList", Text("Comment", block.Description, NextId));
            for (var index = 0; index < block.Networks.Count; index++)
            {
                var network = block.Networks[index];
                var unitId = NextId();
                objects.Add(new XElement(
                    "SW.Blocks.CompileUnit",
                    new XAttribute("ID", unitId),
                    new XAttribute("CompositionName", "CompileUnits"),
                    new XElement(
                        "AttributeList",
                        new XElement("NetworkSource", new NetworkBuilder(symbols, index + 1).Build(network)),
                        new XElement("ProgrammingLanguage", "LAD")),
                    new XElement("ObjectList", Text("Title", network.Title, NextId))));
            }

            var document = new XElement(
                "Document",
                new XElement("Engineering", new XAttribute("version", "V20")),
                new XElement(
                    "SW.Blocks.FB",
                    new XAttribute("ID", blockId),
                    new XElement(
                        "AttributeList",
                        new XElement("AutoNumber", "true"),
                        new XElement("Interface", Interface(block, symbols)),
                        new XElement("MemoryLayout", "Optimized"),
                        new XElement("Name", block.Name),
                        new XElement("Namespace"),
                        new XElement("ProgrammingLanguage", "LAD")),
                    objects));
            return "<?xml version=\"1.0\" encoding=\"utf-8\"?>\n" + document.ToString() + "\n";
        }

        private static XElement Text(string composition, string text, Func<string> nextId) =>
            new XElement(
                "MultilingualText",
                new XAttribute("ID", nextId()),
                new XAttribute("CompositionName", composition),
                new XElement(
                    "ObjectList",
                    new XElement(
                        "MultilingualTextItem",
                        new XAttribute("ID", nextId()),
                        new XAttribute("CompositionName", "Items"),
                        new XElement("AttributeList", new XElement("Culture", Culture), new XElement("Text", text)))));

        private static XElement Interface(LadderBlock block, LadderSymbols symbols) =>
            new XElement(
                Itf + "Sections",
                Section("Input", block.Interface.Inputs, symbols),
                Section("Output", block.Interface.Outputs, symbols),
                Section("InOut", new List<LadderVariable>(), symbols),
                Section("Static", block.Interface.Statics, symbols),
                Section("Temp", new List<LadderVariable>(), symbols),
                Section("Constant", new List<LadderVariable>(), symbols));

        private static XElement Section(string name, List<LadderVariable> variables, LadderSymbols symbols)
        {
            var section = new XElement(Itf + "Section", new XAttribute("Name", name));
            foreach (var variable in variables)
            {
                var member = new XElement(Itf + "Member", new XAttribute("Name", variable.Name));
                switch (variable.Type)
                {
                    case LadderTypes.Timer:
                        member.Add(new XAttribute("Datatype", symbols.InstanceKind(variable.Name) == LadderInstructions.Tof ? "TOF_TIME" : "TON_TIME"));
                        member.Add(new XAttribute("Version", "1.0"));
                        break;
                    case LadderTypes.Counter:
                        member.Add(new XAttribute("Datatype", symbols.InstanceKind(variable.Name) == LadderInstructions.Ctd ? "CTD_INT" : "CTU_INT"));
                        member.Add(new XAttribute("Version", "1.0"));
                        break;
                    default:
                        member.Add(new XAttribute("Datatype", TiaType(variable.Type)));
                        if (variable.Initial is JsonElement initial)
                        {
                            member.Add(new XElement(Itf + "StartValue", StartValue(variable.Type, initial)));
                        }
                        break;
                }
                section.Add(member);
            }
            return section;
        }

        private static string StartValue(string type, JsonElement initial)
        {
            switch (initial.ValueKind)
            {
                case JsonValueKind.True:
                    return "true";
                case JsonValueKind.False:
                    return "false";
                default:
                    var raw = initial.GetRawText();
                    return type == LadderTypes.Real ? RealText(raw) : type == LadderTypes.Time ? TimeText(raw) : raw;
            }
        }

        internal static string TiaType(string type)
        {
            switch (type)
            {
                case LadderTypes.Bool:
                    return "Bool";
                case LadderTypes.Int:
                    return "Int";
                case LadderTypes.DInt:
                    return "DInt";
                case LadderTypes.Real:
                    return "Real";
                case LadderTypes.Time:
                    return "Time";
                default:
                    return type;
            }
        }

        private static string RealText(string number) =>
            number.IndexOfAny(new[] { '.', 'e', 'E' }) >= 0 ? number : number + ".0";

        private static string TimeText(string milliseconds) => "T#" + milliseconds + "MS";

        /// <summary>Where power or a value comes from: the rail, a pin of a part, or an access.</summary>
        private sealed class Source
        {
            public XElement? Owner { get; set; }

            public string? Pin { get; set; }

            public bool IsRail => Owner == null;

            public bool IsAccess => Owner != null && Pin == null;
        }

        /// <summary>One wire: a source and everything it feeds.</summary>
        private sealed class Net
        {
            public Net(Source source)
            {
                Source = source;
            }

            public Source Source { get; }

            public List<XElement> Destinations { get; } = new List<XElement>();
        }

        /// <summary>Builds the parts and wires of one network.</summary>
        private sealed class NetworkBuilder
        {
            private static readonly Source Rail = new Source();

            private readonly LadderSymbols _symbols;
            private readonly int _number;
            private readonly List<XElement> _accesses = new List<XElement>();
            private readonly List<XElement> _parts = new List<XElement>();
            private readonly List<XElement> _open = new List<XElement>();
            private readonly List<Net> _nets = new List<Net>();

            public NetworkBuilder(LadderSymbols symbols, int number)
            {
                _symbols = symbols;
                _number = number;
            }

            public XElement Build(LadderNetwork network)
            {
                var power = Series(network.Conditions, Rail);
                foreach (var output in network.Outputs)
                {
                    Output(output, power);
                }

                // Identifiers in the order TIA Portal itself uses: accesses, parts, open ends, wires.
                var uid = FirstUId;
                foreach (var access in _accesses)
                {
                    access.SetAttributeValue("UId", uid++);
                }
                foreach (var part in _parts)
                {
                    part.SetAttributeValue("UId", uid++);
                    part.Element(Flg + "Instance")?.SetAttributeValue("UId", uid++);
                }
                foreach (var open in _open)
                {
                    open.SetAttributeValue("UId", uid++);
                }
                var wires = new XElement(Flg + "Wires");
                foreach (var net in _nets)
                {
                    var wire = new XElement(Flg + "Wire", new XAttribute("UId", uid++));
                    wire.Add(net.Source.IsRail
                        ? new XElement(Flg + "Powerrail")
                        : net.Source.IsAccess
                            ? new XElement(Flg + "IdentCon", new XAttribute("UId", (string)net.Source.Owner!.Attribute("UId")))
                            : Resolved(NameCon(net.Source.Owner!, net.Source.Pin!)));
                    foreach (var destination in net.Destinations)
                    {
                        wire.Add(Resolved(destination));
                    }
                    wires.Add(wire);
                }
                return new XElement(Flg + "FlgNet", new XElement(Flg + "Parts", _accesses, _parts), wires);
            }

            /// <summary>
            /// Connections are created with a reference to the part or access they point at; once
            /// the identifiers exist, the reference becomes the UId (before Name, as TIA writes it).
            /// </summary>
            private static XElement Resolved(XElement connection)
            {
                var owner = connection.Annotation<XElement>();
                if (owner != null)
                {
                    var name = connection.Attribute("Name");
                    name?.Remove();
                    connection.SetAttributeValue("UId", (string)owner.Attribute("UId"));
                    if (name != null)
                    {
                        connection.Add(name);
                    }
                }
                return connection;
            }

            /// <summary>Walks a series from a source and returns the output of its last element.</summary>
            private Source Series(List<LadderCondition> conditions, Source power)
            {
                foreach (var condition in conditions)
                {
                    power = Condition(condition, power);
                }
                return power;
            }

            private Source Condition(LadderCondition condition, Source power)
            {
                var instruction = condition.Instruction;
                if (instruction == LadderInstructions.Or)
                {
                    var branches = Required(instruction, "branches", condition.Branches);
                    var ends = branches.Select(branch => Series(branch, power)).ToList();
                    var join = Part("O", null, Template("Card", "Cardinality", ends.Count.ToString(CultureInfo.InvariantCulture)));
                    for (var index = 0; index < ends.Count; index++)
                    {
                        Connect(ends[index], join, "in" + (index + 1).ToString(CultureInfo.InvariantCulture));
                    }
                    return Out(join, "out");
                }
                if (LadderInstructions.IsContact(instruction))
                {
                    var contact = Part("Contact", null, instruction == LadderInstructions.NormallyClosed ? Negated() : null);
                    Connect(power, contact, "in");
                    Connect(Operand(Required(instruction, "operand", condition.Operand), null), contact, "operand");
                    return Out(contact, "out");
                }
                if (LadderInstructions.IsEdge(instruction))
                {
                    var edge = Part(instruction == LadderInstructions.RisingEdge ? "PContact" : "NContact", null);
                    // Measured: unlike a plain contact, an edge contact takes its power on "pre".
                    Connect(power, edge, "pre");
                    Connect(Operand(Required(instruction, "operand", condition.Operand), null), edge, "operand");
                    Connect(Operand(Required(instruction, "memory", condition.Memory), null), edge, "bit");
                    return Out(edge, "out");
                }
                if (LadderInstructions.IsCompare(instruction))
                {
                    var left = Required(instruction, "left", condition.Left);
                    var right = Required(instruction, "right", condition.Right);
                    var type = NumericType(instruction, left, right);
                    var compare = Part(Pascal(instruction), null, Template("SrcType", "Type", TiaType(type)));
                    Connect(power, compare, "pre");
                    Connect(Operand(left, type), compare, "in1");
                    Connect(Operand(right, type), compare, "in2");
                    return Out(compare, "out");
                }
                throw LadderWriting.UnknownInstruction(Platform, _number, instruction);
            }

            private void Output(LadderOutput output, Source power)
            {
                var instruction = output.Instruction;
                if (LadderInstructions.IsBit(instruction))
                {
                    var coil = Part(instruction == LadderInstructions.Set ? "SCoil" : instruction == LadderInstructions.Reset ? "RCoil" : "Coil", null);
                    Connect(power, coil, "in");
                    Connect(Operand(Required(instruction, "operand", output.Operand), null), coil, "operand");
                    return;
                }
                if (LadderInstructions.IsTimer(instruction))
                {
                    var timer = Part(instruction, "1.0", Instance(Required(instruction, "instance", output.Instance)), Template("time_type", "Type", "Time"));
                    Connect(power, timer, "IN");
                    Connect(Access(TypedConstant(TimeText((output.PresetMs ?? 0).ToString(CultureInfo.InvariantCulture)))), timer, "PT");
                    Open(timer, "Q");
                    Open(timer, "ET");
                    return;
                }
                if (LadderInstructions.IsCounter(instruction))
                {
                    var up = instruction == LadderInstructions.Ctu;
                    var counter = Part(instruction, "1.0", Instance(Required(instruction, "instance", output.Instance)), Template("value_type", "Type", "Int"));
                    Connect(power, counter, up ? "CU" : "CD");
                    Connect(Operand(Required(instruction, "reset", output.Reset), null), counter, up ? "R" : "LD");
                    Connect(Access(Literal("Int", (output.Preset ?? 0).ToString(CultureInfo.InvariantCulture))), counter, "PV");
                    Open(counter, "Q");
                    Open(counter, "CV");
                    return;
                }
                if (LadderInstructions.IsMath(instruction))
                {
                    var in1 = Required(instruction, "in1", output.In1);
                    var in2 = Required(instruction, "in2", output.In2);
                    var result = Required(instruction, "out", output.Out);
                    var type = NumericType(instruction, in1, in2, result);
                    var cardinality = instruction == LadderInstructions.Add || instruction == LadderInstructions.Mul
                        ? Template("Card", "Cardinality", "2")
                        : null;
                    var box = Part(Pascal(instruction), null, cardinality, Template("SrcType", "Type", TiaType(type)));
                    Connect(power, box, "en");
                    Connect(Operand(in1, type), box, "in1");
                    Connect(Operand(in2, type), box, "in2");
                    Store(box, "out", result);
                    return;
                }
                if (instruction == LadderInstructions.Move)
                {
                    var source = Required(instruction, "in", output.In);
                    var result = Required(instruction, "out", output.Out);
                    var move = Part("Move", null, Template("Card", "Cardinality", "1"));
                    Connect(power, move, "en");
                    Connect(Operand(source, _symbols.NumericType(new[] { source, result })), move, "in");
                    Store(move, "out1", result);
                    return;
                }
                throw LadderWriting.UnknownInstruction(Platform, _number, instruction);
            }

            private T Required<T>(string instruction, string field, T? value)
                where T : class =>
                LadderWriting.Required(Platform, _number, instruction, field, value);

            private string NumericType(string instruction, params string[] operands) =>
                _symbols.NumericType(operands) ?? throw LadderWriting.MissingField(Platform, _number, instruction, "variable");

            private XElement Part(string name, string? version, params XElement?[] children)
            {
                var part = new XElement(Flg + "Part", new XAttribute("Name", name));
                if (version != null)
                {
                    part.Add(new XAttribute("Version", version));
                }
                part.Add(children.Where(child => child != null));
                _parts.Add(part);
                return part;
            }

            private static XElement Template(string name, string type, string value) =>
                new XElement(Flg + "TemplateValue", new XAttribute("Name", name), new XAttribute("Type", type), value);

            private static XElement Negated() => new XElement(Flg + "Negated", new XAttribute("Name", "operand"));

            private XElement Instance(string name)
            {
                var variable = _symbols.Find(name) ?? throw LadderWriting.UnknownOperand(Platform, _number, name);
                return new XElement(
                    Flg + "Instance",
                    new XAttribute("Scope", "LocalVariable"),
                    new XElement(Flg + "Component", new XAttribute("Name", variable.Name)));
            }

            private static Source Out(XElement part, string pin) => new Source { Owner = part, Pin = pin };

            /// <summary>An access for a variable, a member of an instance or a literal of the given type.</summary>
            private Source Operand(string text, string? literalType)
            {
                var operand = _symbols.Resolve(text);
                if (operand.IsLiteral)
                {
                    switch (literalType)
                    {
                        case LadderTypes.Time:
                            return Access(TypedConstant(TimeText(operand.Text)));
                        case LadderTypes.Real:
                            return Access(Literal("Real", RealText(operand.Text)));
                        case LadderTypes.DInt:
                            return Access(Literal("DInt", operand.Text));
                        default:
                            return Access(Literal("Int", operand.Text));
                    }
                }
                if (operand.Variable == null || (operand.Member != null && operand.Type == null))
                {
                    throw LadderWriting.UnknownOperand(Platform, _number, text);
                }
                var symbol = new XElement(Flg + "Symbol", new XElement(Flg + "Component", new XAttribute("Name", operand.Name)));
                if (operand.Member != null)
                {
                    symbol.Add(new XElement(Flg + "Component", new XAttribute("Name", MemberName(operand))));
                }
                return Access(new XElement(Flg + "Access", new XAttribute("Scope", "LocalVariable"), symbol));
            }

            /// <summary>
            /// The member of an instance as TIA Portal names it. Measured: the output of an IEC
            /// counter is QU (count up) or QD (count down), not Q; timers do use Q.
            /// </summary>
            private string MemberName(LadderOperand operand)
            {
                if (operand.Member == "Q" && operand.Variable?.Type == LadderTypes.Counter)
                {
                    return _symbols.InstanceKind(operand.Name) == LadderInstructions.Ctd ? "QD" : "QU";
                }
                return operand.Member!;
            }

            private static XElement Literal(string type, string value) =>
                new XElement(
                    Flg + "Access",
                    new XAttribute("Scope", "LiteralConstant"),
                    new XElement(Flg + "Constant", new XElement(Flg + "ConstantType", type), new XElement(Flg + "ConstantValue", value)));

            private static XElement TypedConstant(string value) =>
                new XElement(
                    Flg + "Access",
                    new XAttribute("Scope", "TypedConstant"),
                    new XElement(Flg + "Constant", new XElement(Flg + "ConstantValue", value)));

            private Source Access(XElement access)
            {
                _accesses.Add(access);
                return new Source { Owner = access };
            }

            /// <summary>Wires a source to an input pin of a part.</summary>
            private void Connect(Source source, XElement part, string pin) =>
                NetOf(source).Destinations.Add(NameCon(part, pin));

            /// <summary>Wires an output pin of a box to the variable that receives its value.</summary>
            private void Store(XElement part, string pin, string variable)
            {
                var access = Operand(variable, null).Owner!;
                var ident = new XElement(Flg + "IdentCon");
                ident.AddAnnotation(access);
                NetOf(Out(part, pin)).Destinations.Add(ident);
            }

            /// <summary>Leaves an output pin unconnected, as TIA Portal writes it.</summary>
            private void Open(XElement part, string pin)
            {
                var open = new XElement(Flg + "OpenCon");
                _open.Add(open);
                NetOf(Out(part, pin)).Destinations.Add(open);
            }

            private Net NetOf(Source source)
            {
                var net = _nets.FirstOrDefault(candidate =>
                    ReferenceEquals(candidate.Source.Owner, source.Owner) && candidate.Source.Pin == source.Pin);
                if (net == null)
                {
                    net = new Net(source);
                    _nets.Add(net);
                }
                return net;
            }

            private static XElement NameCon(XElement part, string pin)
            {
                var con = new XElement(Flg + "NameCon", new XAttribute("Name", pin));
                con.AddAnnotation(part);
                return con;
            }

            private static string Pascal(string instruction) =>
                instruction.Substring(0, 1) + instruction.Substring(1).ToLowerInvariant();
        }
    }
}
