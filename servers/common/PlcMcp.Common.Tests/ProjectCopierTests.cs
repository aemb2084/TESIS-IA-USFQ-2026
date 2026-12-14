using System.Security.Cryptography;
using PlcMcp.Common.Contract;
using PlcMcp.Common.Projects;

namespace PlcMcp.Common.Tests;

/// <summary>
/// TESIS-TASK-C5-PROYECTO-EXISTENTE: an existing project of the engineer is only ever copied.
/// The original is never opened, changed or deleted.
/// </summary>
public sealed class ProjectCopierTests : IDisposable
{
    private readonly string _root = Path.Combine(Path.GetTempPath(), "plcmcp-copy-" + Guid.NewGuid().ToString("N"));
    private readonly string _work;
    private static readonly DateTime Now = new(2026, 11, 18, 15, 30, 0);

    public ProjectCopierTests()
    {
        _work = Path.Combine(_root, "trabajo");
        Directory.CreateDirectory(Path.Combine(_root, "planta"));
    }

    public void Dispose() => Directory.Delete(_root, true);

    private string Logix(string name = "Linea_3.ACD")
    {
        var file = Path.Combine(_root, "planta", name);
        File.WriteAllText(file, "contenido del proyecto");
        return file;
    }

    private string Tia(string name = "Linea_3", string extension = ".ap20")
    {
        var folder = Path.Combine(_root, "planta", name);
        Directory.CreateDirectory(Path.Combine(folder, "System"));
        File.WriteAllText(Path.Combine(folder, "System", "PEData.plf"), "datos");
        var file = Path.Combine(folder, name + extension);
        File.WriteAllText(file, "proyecto");
        return file;
    }

    private static string Hash(string file)
    {
        using var sha = SHA256.Create();
        return Convert.ToHexString(sha.ComputeHash(File.ReadAllBytes(file)));
    }

    private ProjectCopyResult Copy(string platform, string source) => ProjectCopier.Copy(platform, source, _work, () => Now);

    // Scenario 1: the original keeps its date and its hash; the result is in the copy.
    [Fact]
    public void Scenario1_ALogixProjectIsCopiedToTheWorkFolderAndTheOriginalIsUntouched()
    {
        var source = Logix();
        var hash = Hash(source);
        var stamp = File.GetLastWriteTimeUtc(source);

        var result = Copy(Platforms.Logix, source);

        Assert.Null(result.Error);
        Assert.Equal(Path.Combine(_work, "Linea_3-copia-20261118-153000.ACD"), result.ProjectPath);
        Assert.Equal(hash, Hash(result.ProjectPath!));
        Assert.Equal(hash, Hash(source));
        Assert.Equal(stamp, File.GetLastWriteTimeUtc(source));
    }

    [Fact]
    public void Scenario1_ATiaProjectIsCopiedWithItsWholeFolder()
    {
        var source = Tia();

        var result = Copy(Platforms.Tia, source);

        Assert.Null(result.Error);
        var folder = Path.Combine(_work, "Linea_3-copia-20261118-153000");
        Assert.Equal(Path.Combine(folder, "Linea_3.ap20"), result.ProjectPath);
        Assert.True(File.Exists(Path.Combine(folder, "System", "PEData.plf")));
        Assert.True(File.Exists(source));
    }

    [Fact]
    public void ASecondCopyNeverOverwritesTheFirst()
    {
        var source = Logix();

        var first = Copy(Platforms.Logix, source);
        File.WriteAllText(first.ProjectPath!, "trabajo del agente");
        var second = Copy(Platforms.Logix, source);

        Assert.NotEqual(first.ProjectPath, second.ProjectPath);
        Assert.Equal("trabajo del agente", File.ReadAllText(first.ProjectPath!));
        Assert.Equal(Path.Combine(_work, "Linea_3-copia-20261118-153000-2.ACD"), second.ProjectPath);
    }

    // Scenario 3: a project of another version is not copied; the engineer is told what to do.
    [Theory]
    [InlineData(".ap19")]
    [InlineData(".ap17")]
    [InlineData(".ap21")]
    public void Scenario3_ATiaProjectOfAnotherVersionIsRejectedAndNothingIsCreated(string extension)
    {
        var result = Copy(Platforms.Tia, Tia("Vieja", extension));

        Assert.Null(result.ProjectPath);
        Assert.Equal(Platforms.Tia, result.Error!.Platform);
        Assert.Contains(extension, result.Error.Message);
        Assert.Contains("V20", result.Error.Message);
        Assert.False(Directory.Exists(_work) && Directory.EnumerateFileSystemEntries(_work).Any());
    }

    [Fact]
    public void AFileThatIsNotAProjectOfThePlatformIsRejected()
    {
        var acd = Logix();

        var result = Copy(Platforms.Tia, acd);

        Assert.Null(result.ProjectPath);
        Assert.Contains(".ap20", result.Error!.Message);
        Assert.Contains(".ACD", Copy(Platforms.Logix, Tia()).Error!.Message);
    }

    [Fact]
    public void AProjectThatDoesNotExistIsAnError()
    {
        var result = Copy(Platforms.Logix, Path.Combine(_root, "planta", "No_Hay.ACD"));

        Assert.Null(result.ProjectPath);
        Assert.Contains("No existe", result.Error!.Message);
    }

    // Scenario 4: a project the engineer has open is not forced; no process is closed.
    [Fact]
    public void Scenario4_AProjectInUseIsNotCopiedAndTheEngineerIsAskedToCloseIt()
    {
        var source = Tia();
        using (new FileStream(Path.Combine(Path.GetDirectoryName(source)!, "System", "PEData.plf"), FileMode.Open, FileAccess.ReadWrite, FileShare.None))
        {
            var result = Copy(Platforms.Tia, source);

            Assert.Null(result.ProjectPath);
            Assert.Contains("ciérrelo", result.Error!.Message);
            Assert.Contains("TIA Portal", result.Error.Message);
            Assert.NotEmpty(result.Error.OriginalMessage);
        }
        // Nothing half-copied is left behind.
        Assert.False(Directory.Exists(_work) && Directory.EnumerateFileSystemEntries(_work).Any());
    }

    [Fact]
    public void Scenario4_ALogixProjectOpenInStudio5000IsRecognisedByItsLockFiles()
    {
        var source = Logix();
        File.WriteAllText(Path.ChangeExtension(source, ".Sem"), "");

        var result = Copy(Platforms.Logix, source);

        Assert.Null(result.ProjectPath);
        Assert.Contains("Studio 5000", result.Error!.Message);
        Assert.Contains("ciérrelo", result.Error.Message);
    }

    [Fact]
    public void TheCopyCanBeRemovedWhenTheProjectTurnsOutNotToBeUsable()
    {
        var logix = Copy(Platforms.Logix, Logix()).ProjectPath!;
        var tia = Copy(Platforms.Tia, Tia()).ProjectPath!;

        ProjectCopier.Discard(Platforms.Logix, logix);
        ProjectCopier.Discard(Platforms.Tia, tia);

        Assert.False(Directory.EnumerateFileSystemEntries(_work).Any());
    }
}
