import org.junit.Test;
import org.objectweb.asm.*;
import static org.junit.Assert.*;

/** Execute transformed bytecode against a tiny Paint stand-in, without Android. */
public class FloversGradientDitherFactoryTest {
    private static class Loader extends ClassLoader {
        Class<?> define(byte[] bytes) { return defineClass(null, bytes, 0, bytes.length); }
    }

    private static byte[] paint() {
        ClassWriter writer = new ClassWriter(ClassWriter.COMPUTE_MAXS);
        writer.visit(Opcodes.V1_8, Opcodes.ACC_PUBLIC, "android/graphics/Paint", null, "java/lang/Object", null);
        writer.visitField(Opcodes.ACC_PUBLIC, "flags", "I", null, null).visitEnd();
        writer.visitField(Opcodes.ACC_PUBLIC, "color", "I", null, null).visitEnd();
        MethodVisitor ctor = writer.visitMethod(Opcodes.ACC_PUBLIC, "<init>", "(I)V", null, null);
        ctor.visitCode();
        ctor.visitVarInsn(Opcodes.ALOAD, 0);
        ctor.visitMethodInsn(Opcodes.INVOKESPECIAL, "java/lang/Object", "<init>", "()V", false);
        ctor.visitVarInsn(Opcodes.ALOAD, 0); ctor.visitVarInsn(Opcodes.ILOAD, 1);
        ctor.visitFieldInsn(Opcodes.PUTFIELD, "android/graphics/Paint", "flags", "I");
        ctor.visitInsn(Opcodes.RETURN); ctor.visitMaxs(0, 0); ctor.visitEnd();
        MethodVisitor color = writer.visitMethod(Opcodes.ACC_PUBLIC, "setColor", "(I)V", null, null);
        color.visitCode(); color.visitVarInsn(Opcodes.ALOAD, 0); color.visitVarInsn(Opcodes.ILOAD, 1);
        color.visitFieldInsn(Opcodes.PUTFIELD, "android/graphics/Paint", "color", "I");
        color.visitInsn(Opcodes.RETURN); color.visitMaxs(0, 0); color.visitEnd();
        writer.visitEnd();
        return writer.toByteArray();
    }

    private static byte[] gradient() {
        ClassWriter writer = new ClassWriter(ClassWriter.COMPUTE_MAXS);
        writer.visit(Opcodes.V1_8, Opcodes.ACC_PUBLIC, "GradientProbe", null, "java/lang/Object", null);
        writer.visitField(Opcodes.ACC_PUBLIC, "paint", "Landroid/graphics/Paint;", null, null).visitEnd();
        MethodVisitor ctor = writer.visitMethod(Opcodes.ACC_PUBLIC, "<init>", "(II)V", null, null);
        ctor.visitCode(); ctor.visitVarInsn(Opcodes.ALOAD, 0);
        ctor.visitMethodInsn(Opcodes.INVOKESPECIAL, "java/lang/Object", "<init>", "()V", false);
        ctor.visitVarInsn(Opcodes.ALOAD, 0);
        ctor.visitTypeInsn(Opcodes.NEW, "android/graphics/Paint"); ctor.visitInsn(Opcodes.DUP);
        ctor.visitVarInsn(Opcodes.ILOAD, 1);
        ctor.visitMethodInsn(Opcodes.INVOKESPECIAL, "android/graphics/Paint", "<init>", "(I)V", false);
        ctor.visitFieldInsn(Opcodes.PUTFIELD, "GradientProbe", "paint", "Landroid/graphics/Paint;");
        ctor.visitVarInsn(Opcodes.ALOAD, 0);
        ctor.visitFieldInsn(Opcodes.GETFIELD, "GradientProbe", "paint", "Landroid/graphics/Paint;");
        ctor.visitVarInsn(Opcodes.ILOAD, 2);
        ctor.visitMethodInsn(Opcodes.INVOKEVIRTUAL, "android/graphics/Paint", "setColor", "(I)V", false);
        ctor.visitInsn(Opcodes.RETURN); ctor.visitMaxs(0, 0); ctor.visitEnd(); writer.visitEnd();
        return writer.toByteArray();
    }

    private static byte[] transform(byte[] original) {
        ClassWriter writer = new ClassWriter(0);
        new ClassReader(original).accept(FloversGradientDitherFactory.enableDithering(writer), 0);
        return writer.toByteArray();
    }

    @Test public void addsDitheringAndPreservesExistingFlagsAndColor() throws Exception {
        Loader loader = new Loader(); loader.define(paint());
        Class<?> type = loader.define(transform(gradient()));
        for (int flags : new int[]{0, 1, 5, 9}) {
            Object view = type.getConstructor(int.class, int.class).newInstance(flags, 0x12345678);
            Object paint = type.getField("paint").get(view);
            assertEquals(flags | 4, paint.getClass().getField("flags").getInt(paint));
            assertEquals(0x12345678, paint.getClass().getField("color").getInt(paint));
        }
    }

    @Test public void repeatedTransformationIsSafe() throws Exception {
        Loader loader = new Loader(); loader.define(paint());
        Class<?> type = loader.define(transform(transform(gradient())));
        Object view = type.getConstructor(int.class, int.class).newInstance(1, 42);
        Object paint = type.getField("paint").get(view);
        assertEquals(5, paint.getClass().getField("flags").getInt(paint));
    }

    @Test public void onlyTargetsTheSharedGradientRenderer() {
        assertTrue(FloversGradientDitherFactory.isGradientClass("com.BV.LinearGradient.LinearGradientView"));
        assertFalse(FloversGradientDitherFactory.isGradientClass("android.graphics.Paint"));
        assertFalse(FloversGradientDitherFactory.isGradientClass("com.espressif.provisioning.ESPDevice"));
        assertFalse(FloversGradientDitherFactory.isGradientClass("com.example.AnotherView"));
    }
}
