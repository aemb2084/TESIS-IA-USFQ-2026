using PlcMcp.Common;

namespace PlcMcp.Logix.Tests;

public class ServerInfoTests
{
    // TESIS-BUILD-BASE: the net8.0 server builds and its tests run.
    [Fact]
    public void ServerDeclaresItsNameAndPlatform()
    {
        Assert.Equal("mcp-logix", ServerInfo.Name);
        Assert.Equal(Platforms.Logix, ServerInfo.Platform);
    }
}
