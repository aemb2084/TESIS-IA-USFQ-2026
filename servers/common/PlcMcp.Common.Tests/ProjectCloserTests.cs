using PlcMcp.Common.Contract;
using PlcMcp.Common.Projects;

namespace PlcMcp.Common.Tests;

/// <summary>
/// TESIS-TASK-CONSOLA-CONVERSACION: <c>close_project</c>, the same for both servers. The project
/// the server has open is saved and closed so that the engineer can open it in the engineering
/// software; the session with the software stays.
/// </summary>
public class ProjectCloserTests
{
    private const string Project = @"D:\PLC-Agent\20261126-193930-01\iter-1\Linea_3\Linea_3.ap20";
    private readonly List<string> _log = [];
    private string? _open = Project;
    private int _closings;
    private Exception? _failure;

    private ProjectCloser Closer(string platform = Platforms.Tia) =>
        new(
            platform,
            () => _open,
            () =>
            {
                _closings++;
                if (_failure != null)
                {
                    throw _failure;
                }
                _open = null;
                return Task.CompletedTask;
            },
            _log.Add);

    private static CloseProjectInput Input(string platform = Platforms.Tia) => new() { Platform = platform };

    [Fact]
    public async Task GivenAnOpenProject_WhenItIsClosed_ThenItIsSavedAndClosedOnceAndItsPathComesBack()
    {
        var result = await Closer().CloseAsync(Input());

        Assert.True(result.Closed);
        Assert.Equal(Project, result.ProjectPath);
        Assert.Empty(result.Errors);
        Assert.Equal(1, _closings);
        Assert.Contains(_log, line => line.Contains("[tia]") && line.Contains("close_project"));
    }

    [Fact]
    public async Task GivenNoOpenProject_WhenItIsClosed_ThenNothingHappensAndItIsNotAnError()
    {
        _open = null;

        var result = await Closer().CloseAsync(Input());

        Assert.False(result.Closed);
        Assert.Null(result.ProjectPath);
        Assert.Empty(result.Errors);
        Assert.Equal(0, _closings);
    }

    [Fact]
    public async Task GivenARequestForAnotherPlatform_WhenItIsClosed_ThenTheProjectStaysOpenAndTheErrorSaysWhy()
    {
        var result = await Closer(Platforms.Logix).CloseAsync(Input(Platforms.Tia));

        Assert.False(result.Closed);
        Assert.Equal(0, _closings);
        var error = Assert.Single(result.Errors);
        Assert.Equal(Platforms.Logix, error.Platform);
        Assert.Equal(Messages.WrongPlatform(Platforms.Tia, Platforms.Logix), error.Message);
    }

    [Fact]
    public async Task GivenAProjectThatCannotBeSaved_WhenItIsClosed_ThenItIsReportedWithTheManufacturersTextAndStaysOpen()
    {
        _failure = new InvalidOperationException("The project could not be saved.\r\nDisk full.");

        var result = await Closer().CloseAsync(Input());

        Assert.False(result.Closed);
        // The path tells the engineer which project is still held by the agent.
        Assert.Equal(Project, result.ProjectPath);
        var error = Assert.Single(result.Errors);
        Assert.Equal(PlcErrorKind.Other, error.Kind);
        Assert.Equal(Messages.ProjectNotClosed(), error.Message);
        Assert.Equal("InvalidOperationException: The project could not be saved.  Disk full.", error.OriginalMessage);
    }

    [Fact]
    public async Task EveryResultFitsTheContract()
    {
        var closed = await Closer().CloseAsync(Input());
        var nothing = await Closer().CloseAsync(Input());
        _open = Project;
        _failure = new InvalidOperationException("x");
        var failed = await Closer().CloseAsync(Input());

        foreach (var result in new[] { closed, nothing, failed })
        {
            ContractTests.AssertValid("close_project.output", ContractJson.Serialize(result));
        }
        Assert.Contains("\"project_path\":null", ContractJson.Serialize(nothing));
    }

    [Fact]
    public void TheDescriptionTellsTheModelWhatItDoesWhatItReturnsAndWhenNotToUseIt()
    {
        var text = ProjectCloser.Description("TIA Portal V20");

        Assert.Contains("TIA Portal V20", text);
        Assert.Contains("closed", text);
        Assert.Contains("project_path", text);
        Assert.Contains("Do not use it", text);
        Assert.Contains("\"platform\"", ContractSchemas.ToolInput("close_project").GetRawText());
    }
}
