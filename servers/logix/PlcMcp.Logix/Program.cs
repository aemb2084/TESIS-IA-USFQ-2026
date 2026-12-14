using System.Reflection;
using PlcMcp.Common;
using PlcMcp.Common.Mcp;

namespace PlcMcp.Logix;

/// <summary>Identity of the server, as the MCP handshake reports it.</summary>
public static class ServerInfo
{
    public const string Name = "mcp-logix";
    public const string Platform = Platforms.Logix;

    public static string Version =>
        typeof(ServerInfo).Assembly.GetCustomAttribute<AssemblyInformationalVersionAttribute>()
            ?.InformationalVersion.Split('+')[0] ?? "0.0.0";
}

/// <summary>Entry point of mcp-logix: an MCP server over stdio.</summary>
internal static class Program
{
    private static async Task<int> Main()
    {
        // stdout belongs to the protocol; logs go to stderr, in English, without secrets.
        await using var tools = LogixTools.CreateDefault(Console.Error.WriteLine);
        await ToolHost.RunStdioAsync(ServerInfo.Name, ServerInfo.Version, tools.Registry()).ConfigureAwait(false);
        return 0;
    }
}
