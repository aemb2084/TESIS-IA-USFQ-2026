using System;
using System.Collections.Generic;
using System.Threading;
using System.Threading.Tasks;
using PlcMcp.Common;
using PlcMcp.Common.Session;
using Xunit;

namespace PlcMcp.Tia.Tests
{
    /// <summary>TESIS-TASK-C1-SESION: mcp-tia opens its session through the common supervisor.</summary>
    public class PlatformSessionTests
    {
        private sealed class Launcher : ISessionLauncher
        {
            public Task<IReadOnlyCollection<int>> LaunchAsync(CancellationToken cancellation) =>
                Task.FromResult<IReadOnlyCollection<int>>(new[] { 4242 });
        }

        [Fact]
        public async Task TheServerSupervisesItsSessionWithThePlatformName()
        {
            var supervisor = PlatformSession.Create(new Launcher(), _ => null, _ => { });

            var result = await supervisor.OpenAsync();

            Assert.True(result.Connected);
            Assert.Equal(Platforms.Tia, supervisor.Status().Platform);
            Assert.Equal(new[] { 4242 }, supervisor.OwnedPids);
            Assert.Equal(TimeSpan.FromSeconds(180), supervisor.Options.Timeout);
        }
    }
}
