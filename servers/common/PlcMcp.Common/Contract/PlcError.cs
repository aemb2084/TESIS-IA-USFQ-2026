using System.Text.Json.Serialization;

namespace PlcMcp.Common.Contract;

/// <summary>Values of <c>plc_error.kind</c>.</summary>
public static class PlcErrorKind
{
    public const string Hardware = "hardware";
    public const string Syntax = "syntax";
    public const string Protection = "protection";
    public const string Other = "other";
}

/// <summary>Where an error is: block or routine, network or rung. Both are optional.</summary>
public sealed class PlcErrorLocation
{
    [JsonPropertyName("block")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? Block { get; set; }

    [JsonPropertyName("network")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public int? Network { get; set; }
}

/// <summary>
/// The common error format (<c>schemas/plc_error.schema.json</c>). <see cref="Message"/> is for
/// the engineer, in Spanish; <see cref="OriginalMessage"/> keeps the manufacturer's text.
/// </summary>
public sealed class PlcError
{
    [JsonPropertyName("platform")]
    public string Platform { get; set; } = "";

    [JsonPropertyName("location")]
    public PlcErrorLocation Location { get; set; } = new();

    [JsonPropertyName("kind")]
    public string Kind { get; set; } = PlcErrorKind.Other;

    [JsonPropertyName("message")]
    public string Message { get; set; } = "";

    [JsonPropertyName("original_message")]
    public string OriginalMessage { get; set; } = "";
}
