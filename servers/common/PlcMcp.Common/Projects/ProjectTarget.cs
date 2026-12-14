using System.Text.Json;
using PlcMcp.Common.Contract;

namespace PlcMcp.Common.Projects;

/// <summary>Where a project is created inside the working folder, per platform.</summary>
public static class ProjectTarget
{
    /// <summary>TIA Portal keeps a project in its own folder; a Logix project is one file.</summary>
    public static string PathFor(string platform, string workDir, string projectName) =>
        platform == Platforms.Tia
            ? Path.Combine(workDir, projectName, projectName + ".ap20")
            : Path.Combine(workDir, projectName + ".ACD");

    /// <summary>
    /// The path of what already exists where the project would go, or null. An existing project
    /// is never overwritten.
    /// </summary>
    public static string? FindExisting(string platform, string workDir, string projectName)
    {
        if (platform == Platforms.Tia)
        {
            var folder = Path.Combine(workDir, projectName);
            return Directory.Exists(folder) ? folder : null;
        }
        var file = PathFor(platform, workDir, projectName);
        return File.Exists(file) ? file : null;
    }
}

/// <summary>Errors of project creation in the common format.</summary>
public static class ProjectErrors
{
    public static PlcError AlreadyExists(string platform, string path) =>
        Other(platform, Messages.ProjectAlreadyExists(path));

    public static PlcError Other(string platform, string message, string originalMessage = "") =>
        new()
        {
            Platform = platform,
            Kind = PlcErrorKind.Other,
            Message = message,
            OriginalMessage = originalMessage,
        };
}

/// <summary>Result of reading the arguments of <c>create_project</c>.</summary>
public sealed class CreateProjectInputRead
{
    public CreateProjectInputRead(CreateProjectInput? input, IReadOnlyList<PlcError> errors)
    {
        Input = input;
        Errors = errors;
    }

    /// <summary>The input, or null when it has errors.</summary>
    public CreateProjectInput? Input { get; }

    public IReadOnlyList<PlcError> Errors { get; }
}

/// <summary>
/// Reads and checks the arguments of <c>create_project</c>. A wrong input comes back as errors
/// in the common format, never as an exception.
/// </summary>
public static class CreateProjectInputReader
{
    public static CreateProjectInputRead Read(JsonElement arguments, string platform)
    {
        CreateProjectInput input;
        try
        {
            input = ContractJson.Deserialize<CreateProjectInput>(arguments.GetRawText());
        }
        catch (JsonException error)
        {
            return Fail(platform, Messages.InvalidInput(error.Message));
        }
        var model = input.ProjectModel;
        if (model == null || string.IsNullOrWhiteSpace(model.ProjectName) || model.Controller == null
            || string.IsNullOrWhiteSpace(model.Controller.CatalogRef) || model.Modules == null || model.Tags == null)
        {
            return Fail(platform, Messages.InvalidInput("project_model"));
        }
        if (string.IsNullOrWhiteSpace(input.WorkDir))
        {
            return Fail(platform, Messages.InvalidInput("work_dir"));
        }
        if (model.Platform != platform)
        {
            return Fail(platform, Messages.WrongPlatform(model.Platform, platform));
        }
        var slots = new HashSet<int>(model.Modules.Select(module => module.Slot));
        var orphan = model.Tags.FirstOrDefault(tag => !slots.Contains(tag.Slot));
        if (orphan != null)
        {
            return Fail(platform, Messages.TagWithoutModule(orphan.Name, orphan.Slot));
        }
        return new CreateProjectInputRead(input, Array.Empty<PlcError>());
    }

    private static CreateProjectInputRead Fail(string platform, string message) =>
        new(null, new[] { ProjectErrors.Other(platform, message) });
}
