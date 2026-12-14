using System.Globalization;
using PlcMcp.Common.Contract;

namespace PlcMcp.Common.Projects;

/// <summary>The copy of a project, or the reason there is none.</summary>
public sealed class ProjectCopyResult
{
    public ProjectCopyResult(string? projectPath, PlcError? error)
    {
        ProjectPath = projectPath;
        Error = error;
    }

    /// <summary>Path of the project file of the copy; null when nothing was copied.</summary>
    public string? ProjectPath { get; }

    public PlcError? Error { get; }
}

/// <summary>
/// Copies an existing project of the engineer to the working folder: the agent
/// works on the copy and the original is never opened, changed or deleted. A TIA Portal project
/// is its whole folder; a Logix project is one file.
/// </summary>
public static class ProjectCopier
{
    private const string TiaExtension = ".ap20";
    private const string LogixExtension = ".ACD";

    /// <param name="clock">The time used in the name of the copy; the system clock by default.</param>
    public static ProjectCopyResult Copy(string platform, string sourcePath, string workDir, Func<DateTime>? clock = null)
    {
        var extension = Path.GetExtension(sourcePath);
        var tia = platform == Platforms.Tia;
        var expected = tia ? TiaExtension : LogixExtension;
        if (!string.Equals(extension, expected, StringComparison.OrdinalIgnoreCase))
        {
            // Another version of TIA Portal has its own extension (.ap19, .ap21…).
            var otherVersion = tia && extension.StartsWith(".ap", StringComparison.OrdinalIgnoreCase);
            return Failed(platform, otherVersion
                ? Messages.ProjectOtherVersion(extension)
                : Messages.ProjectWrongFile(platform, expected));
        }
        if (!File.Exists(sourcePath))
        {
            return Failed(platform, Messages.ProjectNotFound(sourcePath));
        }

        var name = Path.GetFileNameWithoutExtension(sourcePath);
        var stamp = (clock ?? (() => DateTime.Now))().ToString("yyyyMMdd-HHmmss", CultureInfo.InvariantCulture);
        var baseName = $"{name}-copia-{stamp}";
        try
        {
            if (!tia && LogixLockFiles(sourcePath).Any(File.Exists))
            {
                return Failed(platform, Messages.ProjectInUse(platform), "lock file next to the project");
            }
            Directory.CreateDirectory(workDir);
            if (tia)
            {
                var target = Free(index => Path.Combine(workDir, baseName + index), Directory.Exists);
                try
                {
                    CopyFolder(Path.GetDirectoryName(Path.GetFullPath(sourcePath))!, target);
                }
                catch
                {
                    RemoveQuietly(() => Directory.Delete(target, true));
                    throw;
                }
                return new ProjectCopyResult(Path.Combine(target, Path.GetFileName(sourcePath)), null);
            }
            var file = Free(index => Path.Combine(workDir, baseName + index + LogixExtension), File.Exists);
            try
            {
                CopyFile(sourcePath, file);
            }
            catch
            {
                RemoveQuietly(() => File.Delete(file));
                throw;
            }
            return new ProjectCopyResult(file, null);
        }
        catch (Exception error) when (error is IOException || error is UnauthorizedAccessException)
        {
            RemoveQuietly(() =>
            {
                if (Directory.Exists(workDir) && !Directory.EnumerateFileSystemEntries(workDir).Any())
                {
                    Directory.Delete(workDir);
                }
            });
            // A file another program holds open: the engineer has the project open.
            return Failed(platform, Messages.ProjectInUse(platform), BlockToolInputs.OneLine(error));
        }
    }

    /// <summary>Removes a copy this class made, when the project turned out not to be usable.</summary>
    public static void Discard(string platform, string copyPath)
    {
        RemoveQuietly(() =>
        {
            if (platform == Platforms.Tia)
            {
                var folder = Path.GetDirectoryName(copyPath);
                if (folder != null && Directory.Exists(folder))
                {
                    Directory.Delete(folder, true);
                }
            }
            else if (File.Exists(copyPath))
            {
                File.Delete(copyPath);
            }
        });
    }

    /// <summary>The first name that does not exist: no suffix, then -2, -3…</summary>
    private static string Free(Func<string, string> path, Func<string, bool> exists)
    {
        var candidate = path("");
        for (var index = 2; exists(candidate); index++)
        {
            candidate = path("-" + index.ToString(CultureInfo.InvariantCulture));
        }
        return candidate;
    }

    private static void CopyFolder(string source, string target)
    {
        Directory.CreateDirectory(target);
        foreach (var file in Directory.GetFiles(source))
        {
            CopyFile(file, Path.Combine(target, Path.GetFileName(file)));
        }
        foreach (var folder in Directory.GetDirectories(source))
        {
            CopyFolder(folder, Path.Combine(target, Path.GetFileName(folder)));
        }
    }

    /// <summary>
    /// Copies by reading: the source is opened for reading only, so it cannot be changed, and a
    /// file another program holds exclusively fails here instead of giving half a project.
    /// </summary>
    private static void CopyFile(string source, string target)
    {
        using var input = new FileStream(source, FileMode.Open, FileAccess.Read, FileShare.Read);
        using var output = new FileStream(target, FileMode.CreateNew, FileAccess.Write, FileShare.None);
        input.CopyTo(output);
    }

    /// <summary>Files Studio 5000 keeps next to a project while it has it open.</summary>
    private static IEnumerable<string> LogixLockFiles(string acdPath) =>
        new[] { ".Sem", ".Wrk" }.Select(extension => Path.ChangeExtension(acdPath, extension));

    private static ProjectCopyResult Failed(string platform, string message, string original = "") =>
        new(null, ProjectErrors.Other(platform, message, original));

    private static void RemoveQuietly(Action remove)
    {
        try
        {
            remove();
        }
        catch (Exception error) when (error is IOException || error is UnauthorizedAccessException)
        {
            // What could not be removed is a leftover in the working folder, never the original.
        }
    }
}
