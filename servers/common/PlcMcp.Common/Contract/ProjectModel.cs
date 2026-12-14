using System.Text.Json.Serialization;

namespace PlcMcp.Common.Contract;

/// <summary>Signal kinds of the contract.</summary>
public static class SignalKinds
{
    public const string DigitalInput = "DI";
    public const string DigitalOutput = "DO";
    public const string AnalogInput = "AI";
    public const string AnalogOutput = "AO";
}

/// <summary>The neutral project model (<c>schemas/project_model.schema.json</c>).</summary>
public sealed class ProjectModel
{
    [JsonPropertyName("platform")]
    public string Platform { get; set; } = "";

    [JsonPropertyName("project_name")]
    public string ProjectName { get; set; } = "";

    [JsonPropertyName("controller")]
    public ControllerSpec Controller { get; set; } = new();

    [JsonPropertyName("rack")]
    public RackSpec Rack { get; set; } = new();

    [JsonPropertyName("modules")]
    public List<ModuleSpec> Modules { get; set; } = new();

    [JsonPropertyName("tags")]
    public List<TagSpec> Tags { get; set; } = new();
}

public sealed class ControllerSpec
{
    [JsonPropertyName("catalog_ref")]
    public string CatalogRef { get; set; } = "";

    [JsonPropertyName("firmware")]
    public string Firmware { get; set; } = "";

    [JsonPropertyName("ip")]
    public string Ip { get; set; } = "";
}

public sealed class RackSpec
{
    [JsonPropertyName("catalog_ref")]
    public string CatalogRef { get; set; } = "";

    [JsonPropertyName("slots")]
    public int Slots { get; set; }
}

public sealed class ModuleSpec
{
    [JsonPropertyName("slot")]
    public int Slot { get; set; }

    [JsonPropertyName("catalog_ref")]
    public string CatalogRef { get; set; } = "";

    [JsonPropertyName("kind")]
    public string Kind { get; set; } = "";

    [JsonPropertyName("channels")]
    public int Channels { get; set; }

    [JsonPropertyName("firmware")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? Firmware { get; set; }
}

public sealed class TagSpec
{
    [JsonPropertyName("name")]
    public string Name { get; set; } = "";

    [JsonPropertyName("kind")]
    public string Kind { get; set; } = "";

    [JsonPropertyName("slot")]
    public int Slot { get; set; }

    [JsonPropertyName("channel")]
    public int Channel { get; set; }

    [JsonPropertyName("reserve")]
    public bool Reserve { get; set; }
}
