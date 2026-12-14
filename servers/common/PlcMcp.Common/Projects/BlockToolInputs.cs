using System.Text.Json;
using PlcMcp.Common.Contract;

namespace PlcMcp.Common.Projects;

/// <summary>
/// Checks shared by the block tools of both servers (import_block, list_blocks, add_block_call).
/// A wrong input comes back as an error in the common format, never as an exception.
/// </summary>
public static class BlockToolInputs
{
    /// <summary>Reads the arguments of a tool; null plus an error when they do not fit the type.</summary>
    public static T? Read<T>(JsonElement arguments, string platform, out PlcError? error)
        where T : class
    {
        try
        {
            error = null;
            return ContractJson.Deserialize<T>(arguments.GetRawText());
        }
        catch (JsonException failure)
        {
            error = ProjectErrors.Other(platform, Messages.InvalidInput(failure.Message));
            return null;
        }
    }

    /// <summary>The error of a request for another platform or for a project that does not exist, or null.</summary>
    public static PlcError? Check(string serverPlatform, string requestPlatform, string projectPath)
    {
        if (!string.Equals(requestPlatform, serverPlatform, StringComparison.Ordinal))
        {
            return ProjectErrors.Other(serverPlatform, Messages.WrongPlatform(requestPlatform, serverPlatform));
        }
        return File.Exists(projectPath)
            ? null
            : ProjectErrors.Other(serverPlatform, Messages.ProjectNotFound(projectPath));
    }

    /// <summary>An error of a block, in the common format.</summary>
    public static PlcError BlockError(string platform, string block, string message, string original = "") =>
        new()
        {
            Platform = platform,
            Location = new PlcErrorLocation { Block = block },
            Kind = PlcErrorKind.Other,
            Message = message,
            OriginalMessage = original,
        };

    /// <summary>The text of an exception of the manufacturer's API on one line.</summary>
    public static string OneLine(Exception error) =>
        error.GetType().Name + ": " + error.Message.Replace("\r", " ").Replace("\n", " ").Trim();
}
