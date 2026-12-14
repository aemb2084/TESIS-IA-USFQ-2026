using System.Text.Json;

namespace PlcMcp.Common.Mcp;

/// <summary>One MCP tool: its contract and the function that runs it.</summary>
public sealed class ToolDefinition
{
    public ToolDefinition(
        string name,
        string description,
        JsonElement inputSchema,
        Func<JsonElement, CancellationToken, Task<string>> handler)
    {
        Name = name;
        Description = description;
        InputSchema = inputSchema;
        Handler = handler;
    }

    public string Name { get; }

    /// <summary>Read by the language model: English, short, says when not to use the tool.</summary>
    public string Description { get; }

    public JsonElement InputSchema { get; }

    /// <summary>Receives the arguments and returns the JSON of the tool output.</summary>
    public Func<JsonElement, CancellationToken, Task<string>> Handler { get; }
}

/// <summary>Outcome of a tool call: the JSON text and whether it is a protocol-level error.</summary>
public sealed class ToolOutcome
{
    public ToolOutcome(string json, bool isError)
    {
        Json = json;
        IsError = isError;
    }

    public string Json { get; }

    public bool IsError { get; }
}

/// <summary>The tools of a server, independent of the transport.</summary>
public sealed class ToolRegistry
{
    private readonly List<ToolDefinition> _tools = new();

    public IReadOnlyList<ToolDefinition> Tools => _tools;

    public void Add(ToolDefinition tool) => _tools.Add(tool);

    /// <summary>
    /// Runs a tool. An unknown tool or an unexpected exception comes back as an error outcome
    /// with the exception type and message; a tool reports its own failures inside its output.
    /// </summary>
    public async Task<ToolOutcome> CallAsync(string name, JsonElement arguments, CancellationToken cancellation)
    {
        var tool = _tools.FirstOrDefault(candidate => candidate.Name == name);
        if (tool == null)
        {
            return Error($"Unknown tool '{name}'.");
        }
        try
        {
            return new ToolOutcome(await tool.Handler(arguments, cancellation).ConfigureAwait(false), false);
        }
        catch (Exception error)
        {
            return Error($"{error.GetType().Name}: {error.Message}");
        }
    }

    private static ToolOutcome Error(string message) =>
        new(JsonSerializer.Serialize(new Dictionary<string, string> { ["error"] = message }), true);
}
