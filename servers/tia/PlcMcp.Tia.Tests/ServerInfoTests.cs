using PlcMcp.Common;
using Xunit;

namespace PlcMcp.Tia.Tests
{
    public class ServerInfoTests
    {
        // TESIS-BUILD-BASE: the net48 server builds and its tests run.
        [Fact]
        public void ServerDeclaresItsNameAndPlatform()
        {
            Assert.Equal("mcp-tia", ServerInfo.Name);
            Assert.Equal(Platforms.Tia, ServerInfo.Platform);
        }
    }
}
