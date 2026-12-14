using PlcMcp.Common.Contract;
using PlcMcp.Common.Projects;

namespace PlcMcp.Common.Tests;

/// <summary>
/// TESIS-TASK-MEMORIA-PROYECTO, story 5: when the engineering software does not open a project
/// because another instance has it open, the error says so and asks the engineer to close it
/// there. Any other cause keeps the message it had.
/// </summary>
public class ProjectOpenFailuresTests
{
    // Measured with TIA Portal V20.
    private const string TiaOpenElsewhere =
        @"EngineeringTargetInvocationException: Error when calling method 'OpenWithUpgrade'. The project "
        + @"D:\PLC-Agent\Cierre_01\Cierre_01.ap20 cannot be accessed. It has already been opened by user TEST on computer PC-01.";

    [Fact]
    public void Scenario1_GivenAProjectOpenInAnotherInstance_ThenTheErrorSaysSoAndAsksToCloseIt()
    {
        var error = ProjectOpenFailures.Error(Platforms.Tia, TiaOpenElsewhere, Messages.ProjectNotRead(Platforms.Tia));

        Assert.Equal(Messages.ProjectOpenElsewhere(Platforms.Tia), error.Message);
        Assert.Contains("abierto en otra instancia de TIA Portal", error.Message);
        Assert.Contains("Ciérrelo", error.Message);
        Assert.Contains("repita la solicitud", error.Message);
        // The agent does not close what it did not open, and the original text is kept.
        Assert.Equal(TiaOpenElsewhere, error.OriginalMessage);
        Assert.Equal(Platforms.Tia, error.Platform);
    }

    [Theory]
    [InlineData("It has ALREADY BEEN OPENED by user TEST")]
    [InlineData("the project has already been opened")]
    public void Scenario1_TheCauseIsRecognisedWhateverTheCase(string original)
    {
        Assert.True(ProjectOpenFailures.IsOpenElsewhere(original));
    }

    [Theory]
    [InlineData("The project was created with a newer version of TIA Portal.")]
    [InlineData("OperationFailedException: Failed to open the project.")]
    [InlineData("")]
    public void Scenario2_GivenAnyOtherCause_ThenTheErrorIsTheOneItWas(string original)
    {
        var read = ProjectOpenFailures.Error(Platforms.Tia, original, Messages.ProjectNotRead(Platforms.Tia));
        var copied = ProjectOpenFailures.Error(Platforms.Logix, original, Messages.ProjectCopyNotOpened(Platforms.Logix));

        Assert.Equal(Messages.ProjectNotRead(Platforms.Tia), read.Message);
        Assert.Equal(Messages.ProjectCopyNotOpened(Platforms.Logix), copied.Message);
        Assert.Equal(original, read.OriginalMessage);
    }

    [Fact]
    public void Scenario1_InStudio5000TheSameTextGivesTheSameMessageWithItsProductName()
    {
        var error = ProjectOpenFailures.Error(Platforms.Logix, "It has already been opened.", Messages.ProjectNotRead(Platforms.Logix));

        Assert.Contains("abierto en otra instancia de Studio 5000", error.Message);
    }
}
