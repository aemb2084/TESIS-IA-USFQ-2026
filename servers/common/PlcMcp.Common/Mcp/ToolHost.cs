using System.Text.Json;
using ModelContextProtocol.Protocol;
using ModelContextProtocol.Server;

namespace PlcMcp.Common.Mcp;

/// <summary>
/// Serves a <see cref="ToolRegistry"/> over stdio with the official MCP SDK. stdout belongs to
/// the protocol: the servers write their logs to stderr.
/// </summary>
public static class ToolHost
{
    private static readonly JsonElement NoArguments = JsonDocument.Parse("{}").RootElement.Clone();

    public static async Task RunStdioAsync(
        string serverName,
        string version,
        ToolRegistry registry,
        CancellationToken cancellation = default)
    {
        var options = new McpServerOptions
        {
            ServerInfo = new Implementation { Name = serverName, Version = version },
            Capabilities = new ServerCapabilities { Tools = new ToolsCapability() },
            Handlers = new McpServerHandlers
            {
                ListToolsHandler = (_, _) => new ValueTask<ListToolsResult>(new ListToolsResult
                {
                    Tools = registry.Tools
                        .Select(tool => new Tool
                        {
                            Name = tool.Name,
                            Description = tool.Description,
                            InputSchema = tool.InputSchema,
                        })
                        .ToList(),
                }),
                CallToolHandler = async (request, token) =>
                {
                    var name = request.Params?.Name ?? "";
                    var arguments = Arguments(request.Params?.Arguments);
                    var outcome = await registry.CallAsync(name, arguments, token).ConfigureAwait(false);
                    return new CallToolResult
                    {
                        Content = new List<ContentBlock> { new TextContentBlock { Text = outcome.Json } },
                        IsError = outcome.IsError,
                    };
                },
            },
        };

        var transport = new StdioServerTransport(serverName);
        var server = McpServer.Create(transport, options);
        try
        {
            await server.RunAsync(cancellation).ConfigureAwait(false);
        }
        finally
        {
            await server.DisposeAsync().ConfigureAwait(false);
        }
    }

    private static JsonElement Arguments(IDictionary<string, JsonElement>? arguments)
    {
        if (arguments == null || arguments.Count == 0)
        {
            return NoArguments;
        }
        using var document = JsonDocument.Parse(JsonSerializer.Serialize(arguments));
        return document.RootElement.Clone();
    }
}
