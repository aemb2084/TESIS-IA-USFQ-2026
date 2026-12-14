using System.Globalization;
using System.Security;
using System.Text;
using PlcMcp.Common;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Ladder;

namespace PlcMcp.Logix;

/// <summary>
/// Writes a neutral Ladder block as an Add-On Instruction in L5X, ready for a partial import
/// under <c>Controller/AddOnInstructionDefinitions</c>. The language model never writes L5X:
/// this is the deterministic translation (same block, same bytes).
///
/// Correspondences measured or fixed in TESIS-TASK-C5-FACTIBILIDAD and -TRADUCTORES:
/// one network is one rung; inputs and outputs are required parameters in interface order;
/// a timer is a <c>TIMER</c> tag with its preset (milliseconds) as default value and reads as
/// <c>.DN</c> / <c>.ACC</c>; a counter is a <c>COUNTER</c> tag; the reset of a CTU and the load
/// of a CTD go in a second branch of the same rung; the output of a CTD is the comparison
/// <c>ACC &lt;= 0</c>; edges are one-shots (<c>ONS</c>); <c>TIME</c> variables are <c>DINT</c>;
/// comparisons and the move use the V38 mnemonics (<c>EQ</c>… <c>LE</c>, <c>MOVE</c>).
/// </summary>
public sealed class L5xLadderWriter : ILadderWriter
{
    /// <summary>XPath under which the file of <see cref="Write"/> is imported.</summary>
    public const string ImportPath = "Controller/AddOnInstructionDefinitions";

    /// <summary>Name of the single routine of the AOI.</summary>
    public const string RoutineName = "Logic";

    private const string Platform = Platforms.Logix;
    private const string Header = "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>";
    private const string ExportOptions =
        "NoRawData L5KData DecoratedData Dependencies ForceProtectedEncoding AllProjDocTrans";

    // A fixed date keeps the translation deterministic; Studio 5000 keeps what the file says.
    private const string Stamp = "2026-01-01T00:00:00.000Z";

    public LadderWriteResult Write(LadderBlock block) =>
        LadderWriting.Run(Platform, block, () => Document(block));

    /// <summary>The neutral text of one rung (<c>XIC(a)OTE(b);</c>).</summary>
    public static string RungText(LadderNetwork network, int number, LadderSymbols symbols)
    {
        var conditions = Series(network.Conditions, number, symbols);
        var outputs = network.Outputs.Select(output => OutputText(output, number, symbols)).ToList();
        var main = conditions + (outputs.Count == 1 ? outputs[0] : Branches(outputs));
        // The reset of a count-up and the load of a count-down start from the left rail.
        var extras = network.Outputs.Select(output => Extra(output, number, symbols)).Where(extra => extra != null).ToList();
        return (extras.Count == 0 ? main : Branches(new[] { main }.Concat(extras.Select(extra => extra!)))) + ";";
    }

    private static string Document(LadderBlock block)
    {
        var symbols = new LadderSymbols(block);
        var presets = Presets(block);
        var text = new StringBuilder();
        text.Append(Header).Append('\n');
        text.Append(CultureInfo.InvariantCulture, $"<RSLogix5000Content SchemaRevision=\"1.0\" SoftwareRevision=\"38.01\" TargetName=\"{Escape(block.Name)}\"");
        text.Append(CultureInfo.InvariantCulture, $" TargetType=\"AddOnInstructionDefinition\" ContainsContext=\"true\" ExportOptions=\"{ExportOptions}\">\n");
        text.Append("<Controller Use=\"Context\" Name=\"Contexto\">\n<AddOnInstructionDefinitions Use=\"Context\">\n");
        text.Append(CultureInfo.InvariantCulture, $"<AddOnInstructionDefinition Use=\"Target\" Name=\"{Escape(block.Name)}\" Revision=\"1.0\"");
        text.Append(" ExecutePrescan=\"false\" ExecutePostscan=\"false\" ExecuteEnableInFalse=\"false\"");
        text.Append(CultureInfo.InvariantCulture, $" CreatedDate=\"{Stamp}\" CreatedBy=\"plc-agent\" EditedDate=\"{Stamp}\" EditedBy=\"plc-agent\" SoftwareRevision=\"v38.01\">\n");
        text.Append(CultureInfo.InvariantCulture, $"<Description>{CData(block.Description)}</Description>\n");

        text.Append("<Parameters>\n");
        text.Append("<Parameter Name=\"EnableIn\" TagType=\"Base\" DataType=\"BOOL\" Usage=\"Input\" Radix=\"Decimal\" Required=\"false\" Visible=\"false\" ExternalAccess=\"Read Only\"/>\n");
        text.Append("<Parameter Name=\"EnableOut\" TagType=\"Base\" DataType=\"BOOL\" Usage=\"Output\" Radix=\"Decimal\" Required=\"false\" Visible=\"false\" ExternalAccess=\"Read Only\"/>\n");
        foreach (var input in block.Interface.Inputs)
        {
            Parameter(text, input, "Input", "Read/Write");
        }
        foreach (var output in block.Interface.Outputs)
        {
            Parameter(text, output, "Output", "Read Only");
        }
        text.Append("</Parameters>\n");

        if (block.Interface.Statics.Count == 0)
        {
            text.Append("<LocalTags/>\n");
        }
        else
        {
            text.Append("<LocalTags>\n");
            foreach (var local in block.Interface.Statics)
            {
                LocalTag(text, local, presets);
            }
            text.Append("</LocalTags>\n");
        }

        text.Append(CultureInfo.InvariantCulture, $"<Routines>\n<Routine Name=\"{RoutineName}\" Type=\"RLL\">\n<RLLContent>\n");
        for (var index = 0; index < block.Networks.Count; index++)
        {
            var network = block.Networks[index];
            text.Append(CultureInfo.InvariantCulture, $"<Rung Number=\"{index}\" Type=\"N\">\n");
            if (network.Title.Length > 0)
            {
                text.Append(CultureInfo.InvariantCulture, $"<Comment>{CData(network.Title)}</Comment>\n");
            }
            text.Append(CultureInfo.InvariantCulture, $"<Text>{CData(RungText(network, index + 1, symbols))}</Text>\n</Rung>\n");
        }
        text.Append("</RLLContent>\n</Routine>\n</Routines>\n");
        text.Append("</AddOnInstructionDefinition>\n</AddOnInstructionDefinitions>\n</Controller>\n</RSLogix5000Content>\n");
        return text.ToString();
    }

    private static void Parameter(StringBuilder text, LadderVariable variable, string usage, string access)
    {
        var type = DataType(variable.Type);
        text.Append(CultureInfo.InvariantCulture, $"<Parameter Name=\"{Escape(variable.Name)}\" TagType=\"Base\" DataType=\"{type}\" Usage=\"{usage}\"");
        // A required parameter is an operand of the call. Inputs and BOOL outputs are; a numeric
        // output is not, so that a call never needs a tag the project does not have: it is read
        // as <instance>.<name>.
        var required = usage == "Input" || variable.Type == LadderTypes.Bool;
        text.Append(CultureInfo.InvariantCulture, $" Radix=\"{Radix(variable.Type)}\" Required=\"{(required ? "true" : "false")}\" Visible=\"true\" ExternalAccess=\"{access}\"");
        Default(text, variable, type, "Parameter");
    }

    private static void LocalTag(StringBuilder text, LadderVariable variable, Dictionary<string, int> presets)
    {
        var name = Escape(variable.Name);
        if (variable.Type is LadderTypes.Timer or LadderTypes.Counter)
        {
            var timer = variable.Type == LadderTypes.Timer;
            var type = timer ? "TIMER" : "COUNTER";
            presets.TryGetValue(variable.Name, out var preset);
            text.Append(CultureInfo.InvariantCulture, $"<LocalTag Name=\"{name}\" DataType=\"{type}\" ExternalAccess=\"None\">\n");
            text.Append(CultureInfo.InvariantCulture, $"<DefaultData Format=\"Decorated\">\n<Structure DataType=\"{type}\">\n");
            text.Append(CultureInfo.InvariantCulture, $"<DataValueMember Name=\"PRE\" DataType=\"DINT\" Radix=\"Decimal\" Value=\"{preset}\"/>\n");
            text.Append("<DataValueMember Name=\"ACC\" DataType=\"DINT\" Radix=\"Decimal\" Value=\"0\"/>\n");
            foreach (var bit in timer ? new[] { "EN", "TT", "DN" } : new[] { "CU", "CD", "DN", "OV", "UN" })
            {
                text.Append(CultureInfo.InvariantCulture, $"<DataValueMember Name=\"{bit}\" DataType=\"BOOL\" Value=\"0\"/>\n");
            }
            text.Append("</Structure>\n</DefaultData>\n</LocalTag>\n");
            return;
        }
        var dataType = DataType(variable.Type);
        text.Append(CultureInfo.InvariantCulture, $"<LocalTag Name=\"{name}\" DataType=\"{dataType}\" Radix=\"{Radix(variable.Type)}\" ExternalAccess=\"None\"");
        Default(text, variable, dataType, "LocalTag");
    }

    /// <summary>Closes a parameter or local tag, with its initial value when it has one.</summary>
    private static void Default(StringBuilder text, LadderVariable variable, string dataType, string element)
    {
        if (variable.Initial is not { } initial)
        {
            text.Append("/>\n");
            return;
        }
        var value = initial.ValueKind switch
        {
            System.Text.Json.JsonValueKind.True => "1",
            System.Text.Json.JsonValueKind.False => "0",
            _ when variable.Type == LadderTypes.Real => RealText(initial.GetRawText()),
            _ => initial.GetRawText(),
        };
        text.Append(">\n<DefaultData Format=\"Decorated\">\n");
        text.Append(CultureInfo.InvariantCulture, $"<DataValue DataType=\"{dataType}\" Radix=\"{Radix(variable.Type)}\" Value=\"{Escape(value)}\"/>\n");
        text.Append(CultureInfo.InvariantCulture, $"</DefaultData>\n</{element}>\n");
    }

    /// <summary>The preset of every timer (milliseconds) and counter, by instance name.</summary>
    private static Dictionary<string, int> Presets(LadderBlock block)
    {
        var presets = new Dictionary<string, int>(StringComparer.OrdinalIgnoreCase);
        foreach (var output in block.Networks.SelectMany(network => network.Outputs))
        {
            if (output.Instance != null && (output.PresetMs ?? output.Preset) is { } preset)
            {
                presets[output.Instance] = preset;
            }
        }
        return presets;
    }

    private static string Series(IEnumerable<LadderCondition> conditions, int number, LadderSymbols symbols) =>
        string.Concat(conditions.Select(condition => ConditionText(condition, number, symbols)));

    private static string Branches(IEnumerable<string> branches) =>
        "[" + string.Join(",", branches.Select(branch => branch + " ")) + "]";

    private static string ConditionText(LadderCondition condition, int number, LadderSymbols symbols)
    {
        var instruction = condition.Instruction;
        if (instruction == LadderInstructions.Or)
        {
            var branches = LadderWriting.Required(Platform, number, instruction, "branches", condition.Branches);
            return Branches(branches.Select(branch => Series(branch, number, symbols)));
        }
        if (LadderInstructions.IsContact(instruction))
        {
            var operand = LadderWriting.Required(Platform, number, instruction, "operand", condition.Operand);
            return ContactText(operand, instruction == LadderInstructions.NormallyClosed, number, symbols);
        }
        if (LadderInstructions.IsEdge(instruction))
        {
            var operand = LadderWriting.Required(Platform, number, instruction, "operand", condition.Operand);
            var memory = LadderWriting.Required(Platform, number, instruction, "memory", condition.Memory);
            return ContactText(operand, instruction == LadderInstructions.FallingEdge, number, symbols)
                + $"ONS({Reference(memory, number, symbols)})";
        }
        if (LadderInstructions.IsCompare(instruction))
        {
            var left = LadderWriting.Required(Platform, number, instruction, "left", condition.Left);
            var right = LadderWriting.Required(Platform, number, instruction, "right", condition.Right);
            // Measured with V38: comparisons are EQ, NE, GT, GE, LT and LE; EQU, GRT… no longer compile.
            return $"{instruction}({Reference(left, number, symbols)},{Reference(right, number, symbols)})";
        }
        throw LadderWriting.UnknownInstruction(Platform, number, instruction);
    }

    /// <summary>
    /// A contact. The output of a count-down has no bit in Logix (<c>DN</c> means ACC &gt;= PRE),
    /// so it is the comparison of its count with zero.
    /// </summary>
    private static string ContactText(string operand, bool negated, int number, LadderSymbols symbols)
    {
        var resolved = symbols.Resolve(operand);
        if (resolved.Member == "Q" && resolved.Variable?.Type == LadderTypes.Counter
            && symbols.InstanceKind(resolved.Name) == LadderInstructions.Ctd)
        {
            return $"{(negated ? "GT" : "LE")}({resolved.Name}.ACC,0)";
        }
        return $"{(negated ? "XIO" : "XIC")}({Reference(operand, number, symbols)})";
    }

    private static string OutputText(LadderOutput output, int number, LadderSymbols symbols)
    {
        var instruction = output.Instruction;
        if (LadderInstructions.IsBit(instruction))
        {
            var operand = LadderWriting.Required(Platform, number, instruction, "operand", output.Operand);
            var mnemonic = instruction switch
            {
                LadderInstructions.Set => "OTL",
                LadderInstructions.Reset => "OTU",
                _ => "OTE",
            };
            return $"{mnemonic}({Reference(operand, number, symbols)})";
        }
        if (LadderInstructions.IsTimer(instruction) || LadderInstructions.IsCounter(instruction))
        {
            var instance = LadderWriting.Required(Platform, number, instruction, "instance", output.Instance);
            // The preset and the accumulated value live in the tag; the text only shows "?".
            return $"{instruction}({Reference(instance, number, symbols)},?,?)";
        }
        if (LadderInstructions.IsMath(instruction))
        {
            var in1 = LadderWriting.Required(Platform, number, instruction, "in1", output.In1);
            var in2 = LadderWriting.Required(Platform, number, instruction, "in2", output.In2);
            var result = LadderWriting.Required(Platform, number, instruction, "out", output.Out);
            return $"{instruction}({Reference(in1, number, symbols)},{Reference(in2, number, symbols)},{Reference(result, number, symbols)})";
        }
        if (instruction == LadderInstructions.Move)
        {
            var source = LadderWriting.Required(Platform, number, instruction, "in", output.In);
            var result = LadderWriting.Required(Platform, number, instruction, "out", output.Out);
            // Measured with V38: the move instruction is MOVE; MOV is not an output instruction any more.
            return $"MOVE({Reference(source, number, symbols)},{Reference(result, number, symbols)})";
        }
        throw LadderWriting.UnknownInstruction(Platform, number, instruction);
    }

    /// <summary>The extra branch of a counter: reset of a CTU, load of a CTD.</summary>
    private static string? Extra(LadderOutput output, int number, LadderSymbols symbols)
    {
        if (!LadderInstructions.IsCounter(output.Instruction))
        {
            return null;
        }
        var instance = Reference(LadderWriting.Required(Platform, number, output.Instruction, "instance", output.Instance), number, symbols);
        var reset = LadderWriting.Required(Platform, number, output.Instruction, "reset", output.Reset);
        var contact = ContactText(reset, false, number, symbols);
        return output.Instruction == LadderInstructions.Ctu
            ? $"{contact}RES({instance})"
            : string.Create(CultureInfo.InvariantCulture, $"{contact}MOVE({output.Preset ?? 0},{instance}.ACC)");
    }

    /// <summary>An operand as Logix writes it: the declared name, and DN/ACC for the members.</summary>
    private static string Reference(string operand, int number, LadderSymbols symbols)
    {
        var resolved = symbols.Resolve(operand);
        if (resolved.IsLiteral)
        {
            return resolved.Text;
        }
        if (resolved.Variable == null)
        {
            throw LadderWriting.UnknownOperand(Platform, number, operand);
        }
        return resolved.Member switch
        {
            null => resolved.Name,
            "Q" => resolved.Name + ".DN",
            "ET" or "CV" => resolved.Name + ".ACC",
            _ => throw LadderWriting.UnknownOperand(Platform, number, operand),
        };
    }

    private static string DataType(string type) => type switch
    {
        LadderTypes.Bool => "BOOL",
        LadderTypes.Int => "INT",
        LadderTypes.Real => "REAL",
        // DINT, and TIME as a number of milliseconds.
        _ => "DINT",
    };

    private static string Radix(string type) => type == LadderTypes.Real ? "Float" : "Decimal";

    private static string RealText(string number) =>
        number.IndexOfAny(['.', 'e', 'E']) >= 0 ? number : number + ".0";

    private static string CData(string value) => "<![CDATA[" + value.Replace("]]>", "]]]]><![CDATA[>") + "]]>";

    private static string Escape(string value) => SecurityElement.Escape(value) ?? "";
}
