using PlcMcp.Common.Session;

namespace PlcMcp.Logix;

/// <summary>Builds the session supervisor of mcp-logix with the options of the environment.</summary>
public static class PlatformSession
{
    public static SessionSupervisor Create(
        ISessionLauncher launcher,
        Func<string, string?>? environment = null,
        Action<string>? log = null) =>
        new(
            ServerInfo.Platform,
            launcher,
            new ProcessTerminator(),
            SessionOptions.FromEnvironment(environment),
            log);
}
