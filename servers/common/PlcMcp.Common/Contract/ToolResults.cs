using System.Text.Json;
using System.Text.Json.Serialization;

namespace PlcMcp.Common.Contract;

/// <summary>Input of <c>create_project</c> (<c>schemas/create_project.input.schema.json</c>).</summary>
public sealed class CreateProjectInput
{
    [JsonPropertyName("project_model")]
    public ProjectModel ProjectModel { get; set; } = new();

    [JsonPropertyName("work_dir")]
    public string WorkDir { get; set; } = "";
}

/// <summary>Something the platform could not create, with what the engineer has to do by hand.</summary>
public sealed class NotCreatedItem
{
    [JsonPropertyName("item")]
    public string Item { get; set; } = "";

    [JsonPropertyName("manual_instruction")]
    public string ManualInstruction { get; set; } = "";

    [JsonPropertyName("original_message")]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public string? OriginalMessage { get; set; }
}

/// <summary>Output of <c>create_project</c> (<c>schemas/create_project.output.schema.json</c>).</summary>
public sealed class CreateProjectResult
{
    [JsonPropertyName("project_path")]
    public string? ProjectPath { get; set; }

    [JsonPropertyName("created")]
    public List<string> Created { get; set; } = new();

    [JsonPropertyName("not_created")]
    public List<NotCreatedItem> NotCreated { get; set; } = new();

    [JsonPropertyName("errors")]
    public List<PlcError> Errors { get; set; } = new();
}

/// <summary>Input of <c>compile_project</c>.</summary>
public sealed class CompileProjectInput
{
    [JsonPropertyName("project_path")]
    public string ProjectPath { get; set; } = "";
}

/// <summary>Output of <c>compile_project</c> (<c>schemas/compile_project.output.schema.json</c>).</summary>
public sealed class CompileProjectResult
{
    [JsonPropertyName("success")]
    public bool Success { get; set; }

    [JsonPropertyName("errors")]
    public List<PlcError> Errors { get; set; } = new();

    [JsonPropertyName("warnings")]
    public List<PlcError> Warnings { get; set; } = new();

    [JsonPropertyName("elapsed_s")]
    public double ElapsedS { get; set; }
}

/// <summary>Input of <c>close_project</c> (<c>schemas/close_project.input.schema.json</c>).</summary>
public sealed class CloseProjectInput
{
    [JsonPropertyName("platform")]
    public string Platform { get; set; } = "";
}

/// <summary>Output of <c>close_project</c> (<c>schemas/close_project.output.schema.json</c>).</summary>
public sealed class CloseProjectResult
{
    [JsonPropertyName("closed")]
    public bool Closed { get; set; }

    /// <summary>The project that was closed, or that is still open; null when none was open.</summary>
    [JsonPropertyName("project_path")]
    public string? ProjectPath { get; set; }

    [JsonPropertyName("errors")]
    public List<PlcError> Errors { get; set; } = new();
}

/// <summary>One serializer configuration for every contract type, in both servers.</summary>
public static class ContractJson
{
    private static readonly JsonSerializerOptions Options = new()
    {
        Encoder = System.Text.Encodings.Web.JavaScriptEncoder.UnsafeRelaxedJsonEscaping,
    };

    public static string Serialize<T>(T value) => JsonSerializer.Serialize(value, Options);

    public static T Deserialize<T>(string json) =>
        JsonSerializer.Deserialize<T>(json, Options)
        ?? throw new JsonException("The JSON document is null.");
}
