using PlcMcp.Common;

namespace PlcMcp.Common.Tests;

public class CommonInfoTests
{
    // TESIS-BUILD-BASE: dotnet test runs at least one test of the shared library.
    [Fact]
    public void LibraryIsReferenced() => Assert.Equal("PlcMcp.Common", CommonInfo.Name);
}
