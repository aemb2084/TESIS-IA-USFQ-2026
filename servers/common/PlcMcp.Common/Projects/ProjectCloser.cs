using PlcMcp.Common.Contract;

namespace PlcMcp.Common.Projects;

/// <summary>
/// <c>close_project</c> of both servers: saves and closes the project the server has open, so
/// that the engineer can open it in the engineering software. The session with the software
/// stays, and the next call that names the project opens it again.
/// </summary>
public sealed class ProjectCloser
{
    private const string Tool = "close_project";

    private readonly string _platform;
    private readonly Func<string?> _openProjectPath;
    private readonly Func<Task> _saveAndClose;
    private readonly Action<string> _log;

    /// <param name="platform">The platform of the server.</param>
    /// <param name="openProjectPath">Path of the project that is open, or null. It never opens a session.</param>
    /// <param name="saveAndClose">Saves the open project and closes it; an exception leaves it open.</param>
    /// <param name="log">Receives the log lines (English, no secrets).</param>
    public ProjectCloser(string platform, Func<string?> openProjectPath, Func<Task> saveAndClose, Action<string> log)
    {
        _platform = platform;
        _openProjectPath = openProjectPath;
        _saveAndClose = saveAndClose;
        _log = log;
    }

    /// <summary>The description the model reads; <paramref name="product"/> as the manufacturer writes it.</summary>
    public static string Description(string product) =>
        $"Save and close the project this server has open in {product}, so that the engineer can "
        + $"open it there. The session with {product} stays and the next call opens the project "
        + "again. Returns closed, project_path (the project that was closed, or that is still open "
        + "when closing failed; null when none was open) and errors. Do not use it between the "
        + "calls of one request: every call after it has to open the project again.";

    public async Task<CloseProjectResult> CloseAsync(CloseProjectInput input)
    {
        var result = new CloseProjectResult();
        if (!string.Equals(input.Platform, _platform, StringComparison.Ordinal))
        {
            result.Errors.Add(ProjectErrors.Other(_platform, Messages.WrongPlatform(input.Platform, _platform)));
            return result;
        }
        var path = _openProjectPath();
        if (path == null)
        {
            _log($"[{_platform}] {Tool}: no project is open");
            return result;
        }
        result.ProjectPath = path;
        try
        {
            await _saveAndClose().ConfigureAwait(false);
            result.Closed = true;
            _log($"[{_platform}] {Tool}: saved and closed {path}");
        }
        catch (Exception error)
        {
            var original = BlockToolInputs.OneLine(error);
            result.Errors.Add(ProjectErrors.Other(_platform, Messages.ProjectNotClosed(), original));
            _log($"[{_platform}] {Tool}: {path} is still open: {original}");
        }
        return result;
    }
}
