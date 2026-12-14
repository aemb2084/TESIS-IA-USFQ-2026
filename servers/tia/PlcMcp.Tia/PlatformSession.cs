using System;
using PlcMcp.Common.Session;

namespace PlcMcp.Tia
{
    /// <summary>Builds the session supervisor of mcp-tia with the options of the environment.</summary>
    public static class PlatformSession
    {
        public static SessionSupervisor Create(
            ISessionLauncher launcher,
            Func<string, string?>? environment = null,
            Action<string>? log = null) =>
            new SessionSupervisor(
                ServerInfo.Platform,
                launcher,
                new ProcessTerminator(),
                SessionOptions.FromEnvironment(environment),
                log);
    }
}
