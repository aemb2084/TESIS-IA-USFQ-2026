using System.Text.Json.Serialization;
using System.Text.RegularExpressions;

namespace PlcMcp.Common.Contract;

/// <summary>Input of <c>update_tags</c> (<c>schemas/update_tags.input.schema.json</c>).</summary>
public sealed class UpdateTagsInput
{
    [JsonPropertyName("platform")]
    public string Platform { get; set; } = "";

    [JsonPropertyName("project_path")]
    public string ProjectPath { get; set; } = "";

    [JsonPropertyName("tags")]
    public List<TagUpdate> Tags { get; set; } = new();
}

/// <summary>What one tag gets: a new name, a comment or both. A field left out changes nothing.</summary>
public sealed class TagUpdate
{
    private static readonly Regex NamePattern = new("^[A-Za-z_][A-Za-z0-9_]{0,39}$", RegexOptions.CultureInvariant);

    /// <summary>The tag as the project names it now.</summary>
    [JsonPropertyName("name")]
    public string Name { get; set; } = "";

    [JsonPropertyName("new_name")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? NewName { get; set; }

    /// <summary>The comment (TIA Portal) or description (Studio 5000); an empty string removes it.</summary>
    [JsonPropertyName("comment")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? Comment { get; set; }

    /// <summary>Whether a name is one both platforms accept (the pattern of the contract).</summary>
    public static bool IsValidName(string name) => NamePattern.IsMatch(name);
}

/// <summary>A tag the platform changed.</summary>
public sealed class UpdatedTag
{
    /// <summary>The tag as it was asked for.</summary>
    [JsonPropertyName("name")]
    public string Name { get; set; } = "";

    /// <summary>The name the tag has after the call.</summary>
    [JsonPropertyName("new_name")]
    public string NewName { get; set; } = "";

    [JsonPropertyName("renamed")]
    public bool Renamed { get; set; }

    [JsonPropertyName("commented")]
    public bool Commented { get; set; }
}

/// <summary>Something the platform cannot write, with what the engineer has to do by hand.</summary>
public sealed class NotUpdatedTag
{
    [JsonPropertyName("name")]
    public string Name { get; set; } = "";

    [JsonPropertyName("manual_instruction")]
    public string ManualInstruction { get; set; } = "";
}

/// <summary>Output of <c>update_tags</c> (<c>schemas/update_tags.output.schema.json</c>).</summary>
public sealed class UpdateTagsResult
{
    [JsonPropertyName("updated")]
    public List<UpdatedTag> Updated { get; set; } = new();

    [JsonPropertyName("not_updated")]
    public List<NotUpdatedTag> NotUpdated { get; set; } = new();

    [JsonPropertyName("errors")]
    public List<PlcError> Errors { get; set; } = new();
}
