using PlcMcp.Common.Contract;
using PlcMcp.Common.Errors;

namespace PlcMcp.Common.Tests;

/// <summary>
/// TESIS-TASK-C3-COMPILAR: translators of the compiler messages of each manufacturer to the
/// common error format. The messages are the ones this project's own runs produced
/// (TESIS-IA evidence 0004, 0043 and 0047, and later measurements), not extracts
/// of manuals.
/// </summary>
public class CompilerMessageTests
{
    // ---------------------------------------------------------------- TIA Portal

    [Fact]
    public void Scenario2_GivenTheConfidentialDataPasswordMessage_ThenAProtectionErrorOfTia()
    {
        const string original = "Password for confidential PLC configuration data is not configured in the PLC.";

        var error = TiaMessageTranslator.Translate(original);

        Assert.Equal(PlcErrorKind.Protection, error.Kind);
        Assert.Equal(Platforms.Tia, error.Platform);
        Assert.Equal(original, error.OriginalMessage);
        Assert.Contains("datos confidenciales", error.Message);
    }

    [Theory]
    [InlineData("If access control via access level is enabled and a higher access level (= access without login) than full access (no protection) is set, the password for full access (no protection) must be set.")]
    [InlineData("The PLC communication certificate cannot be configured without the password for confidential PLC configuration data. Enter the password.")]
    [InlineData("At least one user must have the following runtime right: Full access")]
    [InlineData("The S7-1500 CPU display does not contain any password protection.")]
    // TESIS-TASK-C1-S7-1200-PROTECCION: the warning of a CPU created without protection.
    [InlineData("PLC_1 does not contain a configured protection level")]
    public void TheProtectionMessagesMeasuredInTiaPortalAreRecognised(string original)
    {
        var error = TiaMessageTranslator.Translate(original);
        Assert.Equal(PlcErrorKind.Protection, error.Kind);
        Assert.Equal(original, error.OriginalMessage);
        Assert.NotEqual(original, error.Message);
    }

    // TESIS-TASK-C1-S7-1200-PROTECCION: measured with an S7-1200 whose slot 8 was left empty
    // between two signal modules.
    [Fact]
    public void AGapBetweenTheModulesOfTiaIsAHardwareErrorThatSaysWhatToDo()
    {
        const string original = "There is a gap in the rack: slot 8";

        var error = TiaMessageTranslator.Translate(original);

        Assert.Equal(PlcErrorKind.Hardware, error.Kind);
        Assert.Equal(original, error.OriginalMessage);
        Assert.Contains("ranura vacía", error.Message);
    }

    [Fact]
    public void ThePathOfATiaMessageBecomesItsLocation()
    {
        var error = TiaMessageTranslator.Translate(
            "At least one user must have the following runtime right: Full access", "Users and roles");
        Assert.Equal("Users and roles", error.Location.Block);
        Assert.Null(TiaMessageTranslator.Translate("x", "").Location.Block);
    }

    [Fact]
    public void Scenario3_GivenAnUnknownTiaMessage_ThenKindOtherWithTheWholeOriginal()
    {
        const string original = "Some message of the compiler that no pattern knows (code 4711).";

        var error = TiaMessageTranslator.Translate(original);

        Assert.Equal(PlcErrorKind.Other, error.Kind);
        Assert.Equal(original, error.OriginalMessage);
        Assert.NotEmpty(error.Message);
    }

    // ---------------------------------------------------------------- Studio 5000

    [Fact]
    public void AnAliasWithoutTargetIsAHardwareErrorOfLogixWithoutTheLocalPath()
    {
        const string original =
            @"RxTAG_ALIAS_TARGET_NOT_FOUND - The target of this alias was not found. (C:\Users\someone\work\Via1.ACD)";

        var error = LogixMessageTranslator.Translate(original);

        Assert.Equal(PlcErrorKind.Hardware, error.Kind);
        Assert.Equal(Platforms.Logix, error.Platform);
        Assert.StartsWith("RxTAG_ALIAS_TARGET_NOT_FOUND - The target of this alias was not found.", error.OriginalMessage);
        Assert.DoesNotContain("someone", error.OriginalMessage);
        Assert.Contains("alias", error.Message);
        Assert.Null(error.Location.Block);
    }

    [Fact]
    public void AMissingModuleProfileIsAHardwareErrorOfLogix()
    {
        var error = LogixMessageTranslator.Translate(
            "RxIOCsE_PROFILE_NOT_FOUND - Module profile could not be found.  This could indicate the module profile is not installed.");
        Assert.Equal(PlcErrorKind.Hardware, error.Kind);
        Assert.Contains("perfil", error.Message);
    }

    [Fact]
    public void Scenario3_GivenAnUnknownLogixMessage_ThenKindOtherWithTheWholeOriginal()
    {
        const string original = "RxSOMETHING_NEW - A message this project has never seen.";

        var error = LogixMessageTranslator.Translate(original);

        Assert.Equal(PlcErrorKind.Other, error.Kind);
        Assert.Equal(original, error.OriginalMessage);
    }

    [Fact]
    public void AnEmptyMessageIsStillAnErrorNeverDiscarded()
    {
        Assert.Equal(PlcErrorKind.Other, LogixMessageTranslator.Translate("").Kind);
        Assert.NotEmpty(LogixMessageTranslator.Translate("").Message);
        Assert.NotEmpty(TiaMessageTranslator.Translate("").Message);
    }

    // ------------------------------------------- TESIS-TASK-C5-IMPORTAR-BLOQUE: program errors

    // Measured in TIA Portal V20: the block and the network are the
    // parents of the message, not its own path.
    [Fact]
    public void C5_Scenario2_AnUndeclaredTagOfTiaComesWithItsBlockAndItsNetwork()
    {
        var error = TiaMessageTranslator.Translate(
            "Tag #NoDeclarado not defined.", "Network 2", new[] { "PLC_1", "Program blocks", "Motor_FB (FB1)" });

        Assert.Equal(PlcErrorKind.Syntax, error.Kind);
        Assert.Equal("Motor_FB", error.Location.Block);
        Assert.Equal(2, error.Location.Network);
        Assert.Contains("NoDeclarado", error.Message);
        Assert.Equal("Tag #NoDeclarado not defined.", error.OriginalMessage);
    }

    [Fact]
    public void C5_AnUnknownErrorInsideABlockOfTiaIsASyntaxErrorWithItsLocation()
    {
        var error = TiaMessageTranslator.Translate(
            "Some new message of the compiler.", "Network 14", new[] { "PLC_1", "Program blocks", "Grupo", "Todas_Las_Instrucciones (FB7)" });

        Assert.Equal(PlcErrorKind.Syntax, error.Kind);
        Assert.Equal("Todas_Las_Instrucciones", error.Location.Block);
        Assert.Equal(14, error.Location.Network);
        Assert.Equal("Some new message of the compiler.", error.OriginalMessage);
    }

    [Fact]
    public void C5_AMessageOfTheHardwareOfTiaKeepsNoBlock()
    {
        var error = TiaMessageTranslator.Translate(
            "The S7-1500 CPU display does not contain any password protection.", "", new[] { "PLC_1", "Hardware configuration", "CPU display_1" });

        Assert.Equal(PlcErrorKind.Protection, error.Kind);
        Assert.Null(error.Location.Block);
        Assert.Null(error.Location.Network);
    }

    [Theory]
    [InlineData("RxCMP_E_OPERAND_TAGNOTFOUND - Referenced tag is undefined.", "no está declarado")]
    [InlineData("RxCMP_E_AUDIT_OUTPUTS - At least one instruction touching right power rail of rung is not output instruction.", "instrucción de salida")]
    [InlineData("RxCMP_E_AUDIT_INVALIDOPTYPE - Invalid type.", "tipo")]
    public void C5_TheProgramErrorsMeasuredInStudio5000AreSyntaxErrorsWithoutLocation(string original, string expected)
    {
        var error = LogixMessageTranslator.Translate(original + " (D:\\x\\P.ACD)");

        Assert.Equal(PlcErrorKind.Syntax, error.Kind);
        Assert.Null(error.Location.Block);
        Assert.Null(error.Location.Network);
        Assert.Contains(expected, error.Message);
        Assert.Equal(original, error.OriginalMessage);
    }
}
