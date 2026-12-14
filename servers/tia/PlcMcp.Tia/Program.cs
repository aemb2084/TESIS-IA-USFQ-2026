using System;
using System.Reflection;
using System.Threading.Tasks;
using PlcMcp.Common;
using PlcMcp.Common.Mcp;

namespace PlcMcp.Tia
{
    /// <summary>Identity of the server, as the MCP handshake reports it.</summary>
    public static class ServerInfo
    {
        public const string Name = "mcp-tia";
        public const string Platform = Platforms.Tia;

        public static string Version =>
            typeof(ServerInfo).Assembly.GetCustomAttribute<AssemblyInformationalVersionAttribute>()?.InformationalVersion?.Split('+')[0]
            ?? "0.0.0";
    }

    /// <summary>
    /// Entry point of mcp-tia: an MCP server over stdio. Main mentions no Openness type, so the
    /// assembly resolver is in place before the CLR needs Siemens.Engineering.
    /// </summary>
    internal static class Program
    {
        private static async Task<int> Main()
        {
            // stdout belongs to the protocol; logs go to stderr, in English, without secrets.
            Action<string> log = line => Console.Error.WriteLine(line);
            using (var tools = TiaTools.CreateDefault(log))
            {
                await ToolHost.RunStdioAsync(ServerInfo.Name, ServerInfo.Version, tools.Registry()).ConfigureAwait(false);
            }
            return 0;
        }
    }
}
