using PlcMcp.Common;
using PlcMcp.Common.Session;

namespace PlcMcp.Logix.Tests;

/// <summary>TESIS-TASK-C1-SESION: mcp-logix opens its session through the common supervisor.</summary>
public class PlatformSessionTests
{
    private sealed class Launcher : ISessionLauncher
    {
        public Task<IReadOnlyCollection<int>> LaunchAsync(CancellationToken cancellation) =>
            Task.FromResult<IReadOnlyCollection<int>>(Array.Empty<int>());
    }

    [Fact]
    public async Task TheServerSupervisesItsSessionWithThePlatformName()
    {
        var supervisor = PlatformSession.Create(new Launcher(), _ => null, _ => { });

        var result = await supervisor.OpenAsync();

        Assert.True(result.Connected);
        Assert.Equal(Platforms.Logix, supervisor.Status().Platform);
        Assert.Empty(supervisor.OwnedPids);
        Assert.Equal(2, supervisor.Options.Retries);
    }
}
