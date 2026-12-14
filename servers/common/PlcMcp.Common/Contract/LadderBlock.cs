using System.Text.Json;
using System.Text.Json.Serialization;

namespace PlcMcp.Common.Contract;

/// <summary>Values of <c>instruction</c> in a <c>ladder_block</c>.</summary>
public static class LadderInstructions
{
    // Conditions.
    public const string NormallyOpen = "NO";
    public const string NormallyClosed = "NC";
    public const string RisingEdge = "P";
    public const string FallingEdge = "N";
    public const string Or = "OR";
    public const string Eq = "EQ";
    public const string Ne = "NE";
    public const string Gt = "GT";
    public const string Ge = "GE";
    public const string Lt = "LT";
    public const string Le = "LE";

    // Outputs.
    public const string Coil = "COIL";
    public const string Set = "SET";
    public const string Reset = "RESET";
    public const string Ton = "TON";
    public const string Tof = "TOF";
    public const string Ctu = "CTU";
    public const string Ctd = "CTD";
    public const string Add = "ADD";
    public const string Sub = "SUB";
    public const string Mul = "MUL";
    public const string Div = "DIV";
    public const string Move = "MOVE";

    public static bool IsContact(string instruction) => instruction is NormallyOpen or NormallyClosed;

    public static bool IsEdge(string instruction) => instruction is RisingEdge or FallingEdge;

    public static bool IsCompare(string instruction) => instruction is Eq or Ne or Gt or Ge or Lt or Le;

    public static bool IsBit(string instruction) => instruction is Coil or Set or Reset;

    public static bool IsTimer(string instruction) => instruction is Ton or Tof;

    public static bool IsCounter(string instruction) => instruction is Ctu or Ctd;

    public static bool IsMath(string instruction) => instruction is Add or Sub or Mul or Div;
}

/// <summary>Values of <c>type</c> of a variable of a <c>ladder_block</c>.</summary>
public static class LadderTypes
{
    public const string Bool = "BOOL";
    public const string Int = "INT";
    public const string DInt = "DINT";
    public const string Real = "REAL";
    public const string Time = "TIME";
    public const string Timer = "TIMER";
    public const string Counter = "COUNTER";
}

/// <summary>One variable of the interface of a block.</summary>
public sealed class LadderVariable
{
    [JsonPropertyName("name")]
    public string Name { get; set; } = "";

    [JsonPropertyName("type")]
    public string Type { get; set; } = "";

    /// <summary>Optional initial value: a number or a boolean.</summary>
    [JsonPropertyName("initial")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public JsonElement? Initial { get; set; }
}

/// <summary>Inputs, outputs and statics of a block; inputs and outputs keep the call order.</summary>
public sealed class LadderInterface
{
    [JsonPropertyName("inputs")]
    public List<LadderVariable> Inputs { get; set; } = new();

    [JsonPropertyName("outputs")]
    public List<LadderVariable> Outputs { get; set; } = new();

    [JsonPropertyName("statics")]
    public List<LadderVariable> Statics { get; set; } = new();
}

/// <summary>
/// One condition of a network: a contact, an edge, a comparison, or parallel branches
/// (<see cref="LadderInstructions.Or"/>), each branch being a series of conditions.
/// </summary>
public sealed class LadderCondition
{
    [JsonPropertyName("instruction")]
    public string Instruction { get; set; } = "";

    [JsonPropertyName("operand")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? Operand { get; set; }

    [JsonPropertyName("memory")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? Memory { get; set; }

    [JsonPropertyName("left")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? Left { get; set; }

    [JsonPropertyName("right")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? Right { get; set; }

    [JsonPropertyName("branches")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public List<List<LadderCondition>>? Branches { get; set; }
}

/// <summary>One instruction driven by the conditions of a network.</summary>
public sealed class LadderOutput
{
    [JsonPropertyName("instruction")]
    public string Instruction { get; set; } = "";

    [JsonPropertyName("operand")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? Operand { get; set; }

    [JsonPropertyName("instance")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? Instance { get; set; }

    [JsonPropertyName("preset_ms")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public int? PresetMs { get; set; }

    [JsonPropertyName("preset")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public int? Preset { get; set; }

    [JsonPropertyName("reset")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? Reset { get; set; }

    [JsonPropertyName("in1")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? In1 { get; set; }

    [JsonPropertyName("in2")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? In2 { get; set; }

    [JsonPropertyName("in")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? In { get; set; }

    [JsonPropertyName("out")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? Out { get; set; }
}

/// <summary>A network (TIA) or rung (Logix): a series of conditions and the outputs it drives.</summary>
public sealed class LadderNetwork
{
    [JsonPropertyName("title")]
    public string Title { get; set; } = "";

    [JsonPropertyName("conditions")]
    public List<LadderCondition> Conditions { get; set; } = new();

    [JsonPropertyName("outputs")]
    public List<LadderOutput> Outputs { get; set; } = new();
}

/// <summary>
/// The neutral Ladder block (<c>schemas/ladder_block.schema.json</c>): what the language model
/// writes and what both servers translate to their exchange format.
/// </summary>
public sealed class LadderBlock
{
    [JsonPropertyName("name")]
    public string Name { get; set; } = "";

    [JsonPropertyName("description")]
    public string Description { get; set; } = "";

    [JsonPropertyName("interface")]
    public LadderInterface Interface { get; set; } = new();

    [JsonPropertyName("networks")]
    public List<LadderNetwork> Networks { get; set; } = new();
}

/// <summary>Input of <c>import_block</c>.</summary>
public sealed class ImportBlockInput
{
    [JsonPropertyName("platform")]
    public string Platform { get; set; } = "";

    [JsonPropertyName("project_path")]
    public string ProjectPath { get; set; } = "";

    [JsonPropertyName("block")]
    public LadderBlock Block { get; set; } = new();

    [JsonPropertyName("overwrite")]
    public bool Overwrite { get; set; }
}

/// <summary>Output of <c>import_block</c>.</summary>
public sealed class ImportBlockResult
{
    [JsonPropertyName("imported")]
    public bool Imported { get; set; }

    [JsonPropertyName("block_name")]
    public string BlockName { get; set; } = "";

    [JsonPropertyName("created")]
    public List<string> Created { get; set; } = new();

    [JsonPropertyName("errors")]
    public List<PlcError> Errors { get; set; } = new();
}

/// <summary>Input of <c>list_blocks</c>.</summary>
public sealed class ListBlocksInput
{
    [JsonPropertyName("platform")]
    public string Platform { get; set; } = "";

    [JsonPropertyName("project_path")]
    public string ProjectPath { get; set; } = "";
}

/// <summary>Values of <c>kind</c> in the output of <c>list_blocks</c>.</summary>
public static class BlockKinds
{
    public const string Program = "program";
    public const string FunctionBlock = "function_block";
    public const string Function = "function";
    public const string Aoi = "aoi";
    public const string Routine = "routine";
    public const string DataBlock = "data_block";
}

/// <summary>One block, routine or AOI of a project.</summary>
public sealed class BlockInfo
{
    [JsonPropertyName("name")]
    public string Name { get; set; } = "";

    [JsonPropertyName("kind")]
    public string Kind { get; set; } = "";

    [JsonPropertyName("language")]
    public string Language { get; set; } = "";
}

/// <summary>Output of <c>list_blocks</c>.</summary>
public sealed class ListBlocksResult
{
    [JsonPropertyName("blocks")]
    public List<BlockInfo> Blocks { get; set; } = new();

    [JsonPropertyName("errors")]
    public List<PlcError> Errors { get; set; } = new();
}

/// <summary>The tag or literal wired to one parameter of a block call.</summary>
public sealed class BlockArgument
{
    [JsonPropertyName("parameter")]
    public string Parameter { get; set; } = "";

    [JsonPropertyName("operand")]
    public string Operand { get; set; } = "";
}

/// <summary>Input of <c>add_block_call</c>.</summary>
public sealed class AddBlockCallInput
{
    [JsonPropertyName("platform")]
    public string Platform { get; set; } = "";

    [JsonPropertyName("project_path")]
    public string ProjectPath { get; set; } = "";

    [JsonPropertyName("target_block")]
    public string TargetBlock { get; set; } = "";

    [JsonPropertyName("block_name")]
    public string BlockName { get; set; } = "";

    [JsonPropertyName("instance_name")]
    public string InstanceName { get; set; } = "";

    [JsonPropertyName("arguments")]
    public List<BlockArgument> Arguments { get; set; } = new();
}

/// <summary>Output of <c>add_block_call</c>.</summary>
public sealed class AddBlockCallResult
{
    [JsonPropertyName("added")]
    public bool Added { get; set; }

    /// <summary>Number of the new network (TIA, from 1) or rung (Logix, from 0).</summary>
    [JsonPropertyName("network")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public int? Network { get; set; }

    [JsonPropertyName("created")]
    public List<string> Created { get; set; } = new();

    [JsonPropertyName("errors")]
    public List<PlcError> Errors { get; set; } = new();
}

/// <summary>Input of <c>open_project_copy</c>.</summary>
public sealed class OpenProjectCopyInput
{
    [JsonPropertyName("platform")]
    public string Platform { get; set; } = "";

    [JsonPropertyName("source_path")]
    public string SourcePath { get; set; } = "";

    [JsonPropertyName("work_dir")]
    public string WorkDir { get; set; } = "";
}

/// <summary>Output of <c>open_project_copy</c>: the copy every later call works on.</summary>
public sealed class OpenProjectCopyResult
{
    [JsonPropertyName("opened")]
    public bool Opened { get; set; }

    [JsonPropertyName("project_path")]
    public string? ProjectPath { get; set; }

    [JsonPropertyName("controller")]
    public string Controller { get; set; } = "";

    [JsonPropertyName("blocks")]
    public List<BlockInfo> Blocks { get; set; } = new();

    [JsonPropertyName("errors")]
    public List<PlcError> Errors { get; set; } = new();
}

/// <summary>Input of <c>read_project</c>.</summary>
public sealed class ReadProjectInput
{
    [JsonPropertyName("platform")]
    public string Platform { get; set; } = "";

    [JsonPropertyName("project_path")]
    public string ProjectPath { get; set; } = "";
}

/// <summary>The controller of a project that was read; the names are those of project_model.</summary>
public sealed class ControllerInfo
{
    [JsonPropertyName("name")]
    public string Name { get; set; } = "";

    [JsonPropertyName("catalog_ref")]
    public string CatalogRef { get; set; } = "";

    [JsonPropertyName("firmware")]
    public string Firmware { get; set; } = "";

    /// <summary>null when the project has no IP address.</summary>
    [JsonPropertyName("ip")]
    public string? Ip { get; set; }
}

/// <summary>One module of a project that was read.</summary>
public sealed class ModuleInfo
{
    [JsonPropertyName("slot")]
    public int Slot { get; set; }

    [JsonPropertyName("catalog_ref")]
    public string CatalogRef { get; set; } = "";

    [JsonPropertyName("name")]
    public string Name { get; set; } = "";
}

/// <summary>Values of <c>scope</c> of a tag that are not the name of a program.</summary>
public static class TagScopes
{
    public const string Controller = "controller";
}

/// <summary>One tag of a project that was read.</summary>
public sealed class TagInfo
{
    [JsonPropertyName("name")]
    public string Name { get; set; } = "";

    /// <summary>Data type as the platform names it; empty for a Logix alias tag.</summary>
    [JsonPropertyName("type")]
    public string Type { get; set; } = "";

    /// <summary>Logical address (TIA) or alias target (Logix); empty when it has none.</summary>
    [JsonPropertyName("address")]
    public string Address { get; set; } = "";

    [JsonPropertyName("scope")]
    public string Scope { get; set; } = TagScopes.Controller;
}

/// <summary>One variable of an interface that was read; the type is the platform's text.</summary>
public sealed class InterfaceVariable
{
    [JsonPropertyName("name")]
    public string Name { get; set; } = "";

    [JsonPropertyName("type")]
    public string Type { get; set; } = "";
}

/// <summary>The interface of a block as the platform gives it.</summary>
public sealed class BlockInterface
{
    [JsonPropertyName("inputs")]
    public List<InterfaceVariable> Inputs { get; set; } = new();

    [JsonPropertyName("outputs")]
    public List<InterfaceVariable> Outputs { get; set; } = new();

    [JsonPropertyName("statics")]
    public List<InterfaceVariable> Statics { get; set; } = new();
}

/// <summary>One block, routine or AOI of a project that was read, with its interface.</summary>
public sealed class BlockStructure
{
    [JsonPropertyName("name")]
    public string Name { get; set; } = "";

    [JsonPropertyName("kind")]
    public string Kind { get; set; } = "";

    [JsonPropertyName("language")]
    public string Language { get; set; } = "";

    /// <summary>Logix only: the program that owns a routine.</summary>
    [JsonPropertyName("program")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? Program { get; set; }

    /// <summary>null when the block has no interface or it could not be read.</summary>
    [JsonPropertyName("interface")]
    public BlockInterface? Interface { get; set; }

    /// <summary>Why the interface could not be read, for the engineer.</summary>
    [JsonPropertyName("note")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? Note { get; set; }
}

/// <summary>Output of <c>read_project</c>: the structure of a project, without logic.</summary>
public sealed class ReadProjectResult
{
    /// <summary>null when the project could not be read.</summary>
    [JsonPropertyName("controller")]
    public ControllerInfo? Controller { get; set; }

    [JsonPropertyName("modules")]
    public List<ModuleInfo> Modules { get; set; } = new();

    [JsonPropertyName("tags")]
    public List<TagInfo> Tags { get; set; } = new();

    [JsonPropertyName("blocks")]
    public List<BlockStructure> Blocks { get; set; } = new();

    [JsonPropertyName("errors")]
    public List<PlcError> Errors { get; set; } = new();
}

/// <summary>Input of <c>export_block</c>.</summary>
public sealed class ExportBlockInput
{
    [JsonPropertyName("platform")]
    public string Platform { get; set; } = "";

    [JsonPropertyName("project_path")]
    public string ProjectPath { get; set; } = "";

    [JsonPropertyName("block_name")]
    public string BlockName { get; set; } = "";

    /// <summary>Logix only: the program of the routine.</summary>
    [JsonPropertyName("program")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? Program { get; set; }
}

/// <summary>Values of <c>status</c> of a network in the output of <c>export_block</c>.</summary>
public static class NetworkStatus
{
    public const string Converted = "converted";
    public const string Unsupported = "unsupported";
    public const string Empty = "empty";
}

/// <summary>
/// One network or rung that was read: converted to the neutral Ladder, or unsupported with the
/// reason and the manufacturer's text. It is never approximated.
/// </summary>
public sealed class ExportedNetwork
{
    /// <summary>Number of the network (TIA, from 1) or rung (Logix, from 0).</summary>
    [JsonPropertyName("index")]
    public int Index { get; set; }

    [JsonPropertyName("status")]
    public string Status { get; set; } = "";

    [JsonPropertyName("network")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public LadderNetwork? Network { get; set; }

    [JsonPropertyName("reason")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? Reason { get; set; }

    [JsonPropertyName("source")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? Source { get; set; }
}

/// <summary>Output of <c>export_block</c>: the logic of one block, network by network.</summary>
public sealed class ExportBlockResult
{
    [JsonPropertyName("name")]
    public string Name { get; set; } = "";

    /// <summary>null when the block was not found.</summary>
    [JsonPropertyName("kind")]
    public string? Kind { get; set; }

    [JsonPropertyName("language")]
    public string Language { get; set; } = "";

    [JsonPropertyName("interface")]
    public BlockInterface? Interface { get; set; }

    /// <summary>The whole block, only when every network that is not empty was converted.</summary>
    [JsonPropertyName("block")]
    public LadderBlock? Block { get; set; }

    [JsonPropertyName("networks")]
    public List<ExportedNetwork> Networks { get; set; } = new();

    [JsonPropertyName("errors")]
    public List<PlcError> Errors { get; set; } = new();
}

/// <summary>
/// Edit proposal of an existing block (C4): the edited block and the networks the model declares
/// it changed, added or removed. Numbers start at 1.
/// </summary>
public sealed class LadderEdit
{
    [JsonPropertyName("possible")]
    public bool Possible { get; set; }

    [JsonPropertyName("explanation")]
    public string Explanation { get; set; } = "";

    /// <summary>Networks of the block that was read whose logic or title changes.</summary>
    [JsonPropertyName("changed_networks")]
    public List<int> ChangedNetworks { get; set; } = new();

    /// <summary>New networks, as numbered in the edited block.</summary>
    [JsonPropertyName("added_networks")]
    public List<int> AddedNetworks { get; set; } = new();

    /// <summary>Networks of the block that was read that the edited block no longer has.</summary>
    [JsonPropertyName("removed_networks")]
    public List<int> RemovedNetworks { get; set; } = new();

    /// <summary>null when the edit is not possible.</summary>
    [JsonPropertyName("block")]
    public LadderBlock? Block { get; set; }
}

/// <summary>Input of <c>replace_network</c>.</summary>
public sealed class ReplaceNetworkInput
{
    [JsonPropertyName("platform")]
    public string Platform { get; set; } = "";

    [JsonPropertyName("project_path")]
    public string ProjectPath { get; set; } = "";

    [JsonPropertyName("block_name")]
    public string BlockName { get; set; } = "";

    /// <summary>Logix only: the program of the routine.</summary>
    [JsonPropertyName("program")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? Program { get; set; }

    /// <summary>The index export_block gives: from 1 in TIA Portal, from 0 in Studio 5000.</summary>
    [JsonPropertyName("index")]
    public int Index { get; set; }

    [JsonPropertyName("network")]
    public LadderNetwork Network { get; set; } = new();
}

/// <summary>Output of <c>replace_network</c>.</summary>
public sealed class ReplaceNetworkResult
{
    [JsonPropertyName("replaced")]
    public bool Replaced { get; set; }

    [JsonPropertyName("index")]
    public int Index { get; set; }

    [JsonPropertyName("errors")]
    public List<PlcError> Errors { get; set; } = new();
}
